"""Recall - a dictation assistant for people recovering from a brain injury.

Speak, then turn what you said into clean discussion notes, a to-do list, or an
email, and hand it off to Apple Notes.
"""

from __future__ import annotations

import logging
import secrets
from pathlib import Path
from typing import Optional

from fastapi import Cookie, Depends, FastAPI, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import ai_actions, auth, db, transcription
from .config import configuration_warnings, get_settings

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"

logger = logging.getLogger("recall")

app = FastAPI(title="Recall")


@app.on_event("startup")
def _startup() -> None:
    db.init_db()
    for warning in configuration_warnings():
        logger.warning("config: %s", warning)


# --- session helpers -----------------------------------------------------

SESSION_COOKIE = "recall_session"


def current_user(recall_session: Optional[str] = Cookie(default=None)):
    user = db.get_session_user(recall_session or "")
    if user is None:
        raise HTTPException(status_code=401, detail="Please sign in.")
    return user


def _set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=SESSION_COOKIE,
        value=token,
        max_age=settings.session_days * 86400,
        httponly=True,
        samesite="strict",
        secure=settings.secure_cookies,
        path="/",
    )


# --- request models ------------------------------------------------------

class RegisterBegin(BaseModel):
    display_name: str = "You"
    access_code: str = ""


class RegisterComplete(BaseModel):
    token: str
    display_name: str = "You"
    credential: dict


class AuthComplete(BaseModel):
    token: str
    credential: dict


class ActionRequest(BaseModel):
    transcript: str


# --- pages ---------------------------------------------------------------

@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/help")
def help_page() -> FileResponse:
    return FileResponse(STATIC_DIR / "help.html")


@app.get("/api/health")
def health() -> dict:
    settings = get_settings()
    return {
        "status": "ok",
        "openai_configured": bool(settings.openai_api_key),
        "rp_id": settings.rp_id,
    }


# --- auth: passkey registration -----------------------------------------

@app.post("/api/auth/register/begin")
def register_begin(body: RegisterBegin) -> JSONResponse:
    access_code = body.access_code.strip().upper()
    if not db.access_code_is_usable(access_code):
        raise HTTPException(
            status_code=400,
            detail="That code did not work. Check it and try again.",
        )
    options_json, token = auth.begin_registration(body.display_name, access_code)
    return JSONResponse({"options": options_json, "token": token})


@app.post("/api/auth/register/complete")
def register_complete(body: RegisterComplete, response: Response) -> dict:
    import json

    try:
        user_id = auth.complete_registration(
            token=body.token,
            display_name=body.display_name,
            credential_json=json.dumps(body.credential),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    token = db.create_session(user_id)
    _set_session_cookie(response, token)
    return {"ok": True}


# --- auth: passkey sign in ----------------------------------------------

@app.post("/api/auth/login/begin")
def login_begin() -> JSONResponse:
    options_json, token = auth.begin_authentication()
    return JSONResponse({"options": options_json, "token": token})


@app.post("/api/auth/login/complete")
def login_complete(body: AuthComplete, response: Response) -> dict:
    import json

    try:
        user_id = auth.complete_authentication(
            token=body.token,
            credential_json=json.dumps(body.credential),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    token = db.create_session(user_id)
    _set_session_cookie(response, token)
    return {"ok": True}


@app.post("/api/auth/logout")
def logout(response: Response, recall_session: Optional[str] = Cookie(default=None)) -> dict:
    if recall_session:
        db.delete_session(recall_session)
    response.delete_cookie(SESSION_COOKIE, path="/")
    return {"ok": True}


@app.get("/api/auth/me")
def me(user=Depends(current_user)) -> dict:
    return {"display_name": user["display_name"]}


# --- transcription -------------------------------------------------------

@app.post("/api/transcribe")
async def transcribe_audio(
    audio: UploadFile = File(...),
    user=Depends(current_user),
) -> dict:
    data = await audio.read()
    if not data:
        raise HTTPException(status_code=400, detail="No audio was received.")
    suffix = Path(audio.filename or "clip.webm").suffix or ".webm"
    try:
        text = transcription.transcribe(data, suffix=suffix)
    except Exception as exc:  # surfaces a readable message to the UI
        raise HTTPException(status_code=500, detail=f"Could not transcribe audio: {exc}")
    return {"transcript": text}


# --- AI actions ----------------------------------------------------------

@app.post("/api/actions/{kind}")
def run_action(kind: str, body: ActionRequest, user=Depends(current_user)) -> dict:
    action = ai_actions.ACTIONS.get(kind)
    if action is None:
        raise HTTPException(status_code=404, detail="Unknown action.")
    transcript = (body.transcript or "").strip()
    if not transcript:
        raise HTTPException(status_code=400, detail="There is nothing to work with yet.")
    try:
        title, content = action(transcript)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))

    item_id = secrets.token_urlsafe(12)
    db.add_item(item_id, user["id"], kind, title, content, transcript)
    return {"id": item_id, "kind": kind, "title": title, "body": content}


# --- saved items ---------------------------------------------------------

@app.get("/api/items")
def items(user=Depends(current_user)) -> dict:
    rows = db.list_items(user["id"])
    return {
        "items": [
            {
                "id": r["id"],
                "kind": r["kind"],
                "title": r["title"],
                "body": r["body"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]
    }


@app.get("/api/items/{item_id}")
def item_detail(item_id: str, user=Depends(current_user)) -> dict:
    row = db.get_item(item_id, user["id"])
    if row is None:
        raise HTTPException(status_code=404, detail="Not found.")
    return {
        "id": row["id"],
        "kind": row["kind"],
        "title": row["title"],
        "body": row["body"],
        "transcript": row["transcript"],
        "created_at": row["created_at"],
    }


@app.get("/api/items/{item_id}/plain", response_class=PlainTextResponse)
def item_plain(item_id: str, user=Depends(current_user)) -> str:
    """Plain text endpoint an Apple Shortcut can fetch to drop into Notes."""
    row = db.get_item(item_id, user["id"])
    if row is None:
        raise HTTPException(status_code=404, detail="Not found.")
    return f"{row['title']}\n\n{row['body']}"


@app.delete("/api/items/{item_id}")
def remove_item(item_id: str, user=Depends(current_user)) -> dict:
    db.delete_item(item_id, user["id"])
    return {"ok": True}


# static assets (css/js). Mounted last so it does not shadow API routes.
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

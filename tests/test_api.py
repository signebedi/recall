"""End-to-end API tests via TestClient.

WebAuthn verification needs a real authenticator, so the register/login
*complete* handlers are exercised by monkeypatching the auth module's verify
functions; the challenge/token bookkeeping and error paths are tested for real
in test_auth_module.py. OpenAI and faster-whisper are never called: the action
and transcribe tests patch the seams main.py already goes through.
"""

import io
import json
import secrets
import time

from app import ai_actions, auth, db, transcription
from app.main import SESSION_COOKIE


# --- pages and health ------------------------------------------------------

def test_index_serves_html(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]


def test_help_page_serves_html(client):
    r = client.get("/help")
    assert r.status_code == 200
    assert "text/html" in r.headers["content-type"]
    assert "How to use Recall" in r.text


def test_static_assets_served(client):
    r = client.get("/static/js/app.js")
    assert r.status_code == 200


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    data = r.json()
    assert data["status"] == "ok"
    assert data["openai_configured"] is False
    assert data["rp_id"] == "localhost"


# --- auth required ----------------------------------------------------------

def test_protected_endpoints_require_sign_in(client):
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/items").status_code == 401
    assert client.get("/api/items/abc").status_code == 401
    assert client.delete("/api/items/abc").status_code == 401
    assert client.post("/api/actions/notes", json={"transcript": "hi"}).status_code == 401
    assert client.post(
        "/api/transcribe", files={"audio": ("clip.webm", b"x", "audio/webm")}
    ).status_code == 401


def _with_cookie(token):
    """Per-request cookies are deprecated in httpx; a raw header is not."""
    return {"Cookie": f"{SESSION_COOKIE}={token}"}


def test_stale_session_cookie_rejected(client):
    r = client.get("/api/auth/me", headers=_with_cookie("not-a-real-token"))
    assert r.status_code == 401


# --- passkey registration and sign in ----------------------------------------

def test_register_begin_returns_options_and_token(client):
    code = db.create_access_code()
    r = client.post(
        "/api/auth/register/begin",
        json={"display_name": "Sam", "access_code": code},
    )
    assert r.status_code == 200
    data = r.json()
    options = json.loads(data["options"])
    assert options["challenge"]
    assert options["rp"]["id"] == "localhost"
    assert options["user"]["displayName"] == "Sam"
    assert data["token"]


def test_register_begin_without_valid_code_is_400(client):
    for payload in (
        {"display_name": "Sam"},
        {"display_name": "Sam", "access_code": ""},
        {"display_name": "Sam", "access_code": "WRONG2"},
    ):
        r = client.post("/api/auth/register/begin", json=payload)
        assert r.status_code == 400
        assert "code" in r.json()["detail"].lower()


def test_register_begin_accepts_lowercase_code(client):
    code = db.create_access_code()
    r = client.post(
        "/api/auth/register/begin",
        json={"display_name": "Sam", "access_code": f" {code.lower()} "},
    )
    assert r.status_code == 200


def _fake_verification():
    """Stands in for a verified WebAuthn attestation."""
    import types

    return types.SimpleNamespace(
        credential_id=secrets.token_bytes(16),
        credential_public_key=secrets.token_bytes(32),
        sign_count=0,
    )


def test_registration_consumes_access_code(client, monkeypatch):
    monkeypatch.setattr(
        auth, "verify_registration_response", lambda **kw: _fake_verification()
    )
    code = db.create_access_code()

    begin = client.post(
        "/api/auth/register/begin",
        json={"display_name": "Sam", "access_code": code},
    ).json()
    r = client.post(
        "/api/auth/register/complete",
        json={"token": begin["token"], "display_name": "Sam", "credential": {"id": "x"}},
    )
    assert r.status_code == 200
    assert db.get_access_code(code)["used_at"] is not None

    # The code is one-time: a second registration cannot start with it.
    r = client.post(
        "/api/auth/register/begin",
        json={"display_name": "Eve", "access_code": code},
    )
    assert r.status_code == 400


def test_register_begin_rejects_disabled_code(client):
    code = db.create_access_code()
    assert db.disable_access_code(code)
    r = client.post(
        "/api/auth/register/begin",
        json={"display_name": "Sam", "access_code": code},
    )
    assert r.status_code == 400


def test_code_disabled_between_begin_and_complete_is_400(client, monkeypatch):
    monkeypatch.setattr(
        auth, "verify_registration_response", lambda **kw: _fake_verification()
    )
    code = db.create_access_code()
    begin = client.post(
        "/api/auth/register/begin",
        json={"display_name": "Sam", "access_code": code},
    ).json()
    assert db.disable_access_code(code)

    r = client.post(
        "/api/auth/register/complete",
        json={"token": begin["token"], "display_name": "Sam", "credential": {"id": "x"}},
    )
    assert r.status_code == 400
    assert "code" in r.json()["detail"].lower()


def test_register_complete_with_expired_token_is_400(client):
    r = client.post(
        "/api/auth/register/complete",
        json={"token": "bogus", "display_name": "Sam", "credential": {}},
    )
    assert r.status_code == 400
    assert "expired" in r.json()["detail"].lower()


def test_register_complete_sets_session_cookie(client, monkeypatch):
    user_id = secrets.token_urlsafe(16)
    db.create_user(user_id, "Registered")
    monkeypatch.setattr(auth, "complete_registration", lambda **kw: user_id)

    r = client.post(
        "/api/auth/register/complete",
        json={"token": "t", "display_name": "Registered", "credential": {"id": "x"}},
    )
    assert r.status_code == 200
    token = r.cookies[SESSION_COOKIE]
    me = client.get("/api/auth/me", headers=_with_cookie(token))
    assert me.status_code == 200
    assert me.json()["display_name"] == "Registered"


def test_login_begin_returns_options_and_token(client):
    r = client.post("/api/auth/login/begin")
    assert r.status_code == 200
    data = r.json()
    assert json.loads(data["options"])["challenge"]
    assert data["token"]


def test_login_complete_with_expired_token_is_400(client):
    r = client.post(
        "/api/auth/login/complete", json={"token": "bogus", "credential": {}}
    )
    assert r.status_code == 400


def test_login_complete_sets_session_cookie(client, monkeypatch, user_session):
    user_id, _token = user_session
    monkeypatch.setattr(auth, "complete_authentication", lambda **kw: user_id)

    r = client.post(
        "/api/auth/login/complete", json={"token": "t", "credential": {"id": "x"}}
    )
    assert r.status_code == 200
    token = r.cookies[SESSION_COOKIE]
    assert client.get("/api/auth/me", headers=_with_cookie(token)).status_code == 200


def test_logout_invalidates_session(auth_client):
    assert auth_client.get("/api/auth/me").status_code == 200
    assert auth_client.post("/api/auth/logout").status_code == 200
    # The server-side session is gone even if the cookie were replayed.
    assert auth_client.get("/api/auth/me").status_code == 401


# --- AI actions and saved items ----------------------------------------------

def _fake_action(transcript):
    return "Fake Title", f"Cleaned: {transcript}"


def test_action_creates_item(auth_client, monkeypatch):
    monkeypatch.setitem(ai_actions.ACTIONS, "notes", _fake_action)
    r = auth_client.post("/api/actions/notes", json={"transcript": "buy milk"})
    assert r.status_code == 200
    data = r.json()
    assert data["kind"] == "notes"
    assert data["title"] == "Fake Title"
    assert data["body"] == "Cleaned: buy milk"

    detail = auth_client.get(f"/api/items/{data['id']}")
    assert detail.status_code == 200
    assert detail.json()["transcript"] == "buy milk"


def test_unknown_action_is_404(auth_client):
    r = auth_client.post("/api/actions/poem", json={"transcript": "hi"})
    assert r.status_code == 404


def test_empty_transcript_is_400(auth_client):
    r = auth_client.post("/api/actions/notes", json={"transcript": "   "})
    assert r.status_code == 400


def test_action_without_openai_key_is_a_readable_500(auth_client):
    r = auth_client.post("/api/actions/notes", json={"transcript": "hello"})
    assert r.status_code == 500
    assert "OpenAI is not configured" in r.json()["detail"]


def test_items_listed_newest_first(auth_client, user_session, monkeypatch):
    user_id, _ = user_session
    db.add_item("older", user_id, "notes", "Old", "old body", "t")
    monkeypatch.setattr(db, "now", lambda: int(time.time()) + 60)
    db.add_item("newer", user_id, "todo", "New", "new body", "t")

    r = auth_client.get("/api/items")
    ids = [item["id"] for item in r.json()["items"]]
    assert ids == ["newer", "older"]


def test_item_plain_text_for_shortcut(auth_client, user_session):
    user_id, _ = user_session
    db.add_item("plain1", user_id, "email", "Subject line", "Body text.", "t")
    r = auth_client.get("/api/items/plain1/plain")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    assert r.text == "Subject line\n\nBody text."


def test_delete_item(auth_client, user_session):
    user_id, _ = user_session
    db.add_item("gone1", user_id, "notes", "T", "B", "t")
    assert auth_client.delete("/api/items/gone1").status_code == 200
    assert auth_client.get("/api/items/gone1").status_code == 404


def test_items_are_private_to_their_owner(auth_client, user_session):
    other = secrets.token_urlsafe(16)
    db.create_user(other, "Someone Else")
    db.add_item("theirs", other, "notes", "T", "B", "t")

    assert auth_client.get("/api/items/theirs").status_code == 404
    assert auth_client.get("/api/items/theirs/plain").status_code == 404
    ids = [i["id"] for i in auth_client.get("/api/items").json()["items"]]
    assert "theirs" not in ids
    # Deleting someone else's item is a no-op, not a leak.
    auth_client.delete("/api/items/theirs")
    assert db.get_item("theirs", other) is not None


# --- transcription ------------------------------------------------------------

def test_transcribe(auth_client, monkeypatch):
    monkeypatch.setattr(transcription, "transcribe", lambda data, suffix: "hello world")
    r = auth_client.post(
        "/api/transcribe",
        files={"audio": ("clip.webm", io.BytesIO(b"fake-audio"), "audio/webm")},
    )
    assert r.status_code == 200
    assert r.json()["transcript"] == "hello world"


def test_transcribe_empty_upload_is_400(auth_client):
    r = auth_client.post(
        "/api/transcribe",
        files={"audio": ("clip.webm", io.BytesIO(b""), "audio/webm")},
    )
    assert r.status_code == 400


def test_transcribe_failure_is_a_readable_500(auth_client, monkeypatch):
    def boom(data, suffix):
        raise RuntimeError("no model")

    monkeypatch.setattr(transcription, "transcribe", boom)
    r = auth_client.post(
        "/api/transcribe",
        files={"audio": ("clip.webm", io.BytesIO(b"fake-audio"), "audio/webm")},
    )
    assert r.status_code == 500
    assert "Could not transcribe audio" in r.json()["detail"]

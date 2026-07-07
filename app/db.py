"""SQLite persistence.

A single file database keeps the app easy to self-host and back up. Tables:
  users        - one row per person
  credentials  - WebAuthn passkeys belonging to a user
  sessions     - active login sessions (cookie token -> user)
  items        - generated content (notes / todo / email) kept as a memory aid
"""

from __future__ import annotations

import secrets
import sqlite3
import time
from contextlib import contextmanager
from typing import Iterator, Optional

from .config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id           TEXT PRIMARY KEY,
    display_name TEXT NOT NULL,
    created_at   INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS credentials (
    id            TEXT PRIMARY KEY,          -- base64url credential id
    user_id       TEXT NOT NULL,
    public_key    TEXT NOT NULL,             -- base64url COSE public key
    sign_count    INTEGER NOT NULL DEFAULT 0,
    created_at    INTEGER NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS sessions (
    token       TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    expires_at  INTEGER NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS items (
    id          TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL,
    kind        TEXT NOT NULL,               -- notes | todo | email
    title       TEXT NOT NULL,
    body        TEXT NOT NULL,
    transcript  TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
);
"""


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(get_settings().db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with connect() as conn:
        conn.executescript(SCHEMA)


def now() -> int:
    return int(time.time())


# --- users ---------------------------------------------------------------

def create_user(user_id: str, display_name: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO users (id, display_name, created_at) VALUES (?, ?, ?)",
            (user_id, display_name, now()),
        )


def get_user(user_id: str) -> Optional[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()


# --- credentials ---------------------------------------------------------

def add_credential(cred_id: str, user_id: str, public_key: str, sign_count: int) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO credentials (id, user_id, public_key, sign_count, created_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (cred_id, user_id, public_key, sign_count, now()),
        )


def get_credential(cred_id: str) -> Optional[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM credentials WHERE id = ?", (cred_id,)
        ).fetchone()


def get_user_credentials(user_id: str) -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM credentials WHERE user_id = ?", (user_id,)
        ).fetchall()


def update_sign_count(cred_id: str, sign_count: int) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE credentials SET sign_count = ? WHERE id = ?",
            (sign_count, cred_id),
        )


# --- sessions ------------------------------------------------------------

def create_session(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    expires = now() + get_settings().session_days * 86400
    with connect() as conn:
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at, expires_at) "
            "VALUES (?, ?, ?, ?)",
            (token, user_id, now(), expires),
        )
    return token


def get_session_user(token: str) -> Optional[sqlite3.Row]:
    if not token:
        return None
    with connect() as conn:
        row = conn.execute(
            "SELECT u.* FROM sessions s JOIN users u ON u.id = s.user_id "
            "WHERE s.token = ? AND s.expires_at > ?",
            (token, now()),
        ).fetchone()
    return row


def delete_session(token: str) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM sessions WHERE token = ?", (token,))


# --- items ---------------------------------------------------------------

def add_item(item_id: str, user_id: str, kind: str, title: str, body: str, transcript: str) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO items (id, user_id, kind, title, body, transcript, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (item_id, user_id, kind, title, body, transcript, now()),
        )


def list_items(user_id: str, limit: int = 50) -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM items WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        ).fetchall()


def get_item(item_id: str, user_id: str) -> Optional[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM items WHERE id = ? AND user_id = ?",
            (item_id, user_id),
        ).fetchone()


def delete_item(item_id: str, user_id: str) -> None:
    with connect() as conn:
        conn.execute(
            "DELETE FROM items WHERE id = ? AND user_id = ?",
            (item_id, user_id),
        )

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

CREATE TABLE IF NOT EXISTS access_codes (
    code        TEXT PRIMARY KEY,             -- 6 chars from an unambiguous alphabet
    created_at  INTEGER NOT NULL,
    used_at     INTEGER,
    used_by     TEXT,                         -- user id; no FK: consumed just before the user row exists
    disabled_at INTEGER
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


# --- access codes ----------------------------------------------------------

# No 0/O/1/I/L, so a code read out loud or written down cannot be mistyped.
ACCESS_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def create_access_code() -> str:
    """Generate, store, and return a unique one-time registration code."""
    with connect() as conn:
        while True:
            code = "".join(secrets.choice(ACCESS_CODE_ALPHABET) for _ in range(6))
            try:
                conn.execute(
                    "INSERT INTO access_codes (code, created_at) VALUES (?, ?)",
                    (code, now()),
                )
            except sqlite3.IntegrityError:
                continue  # collision; draw again
            return code


def get_access_code(code: str) -> Optional[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM access_codes WHERE code = ?", (code,)
        ).fetchone()


def access_code_is_usable(code: str) -> bool:
    row = get_access_code(code)
    return row is not None and row["used_at"] is None and row["disabled_at"] is None


def use_access_code(code: str, user_id: str) -> bool:
    """Atomically consume an unused, enabled code. Returns False if it was
    already used, disabled, or never existed."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE access_codes SET used_at = ?, used_by = ? "
            "WHERE code = ? AND used_at IS NULL AND disabled_at IS NULL",
            (now(), user_id, code),
        )
        return cur.rowcount == 1


def disable_access_code(code: str) -> bool:
    """Disable an unused code so it can never be redeemed. Returns False if it
    was already used, already disabled, or never existed."""
    with connect() as conn:
        cur = conn.execute(
            "UPDATE access_codes SET disabled_at = ? "
            "WHERE code = ? AND used_at IS NULL AND disabled_at IS NULL",
            (now(), code),
        )
        return cur.rowcount == 1


def list_access_codes() -> list[sqlite3.Row]:
    with connect() as conn:
        return conn.execute(
            "SELECT * FROM access_codes ORDER BY created_at DESC"
        ).fetchall()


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

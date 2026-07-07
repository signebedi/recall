"""Test fixtures.

Settings are read from the environment at import time (class attributes on
Settings) and cached with lru_cache, so the environment MUST be pinned here,
before anything imports the app. The suite runs against a temp SQLite file and
never needs an OpenAI key or a whisper model.
"""

import os
import secrets
import tempfile

_db_fd, _db_path = tempfile.mkstemp(prefix="recall-test-", suffix=".db")
os.close(_db_fd)

os.environ["DB_PATH"] = _db_path
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["RP_ID"] = "localhost"
os.environ["ORIGIN"] = "http://localhost:8000"
os.environ["SESSION_DAYS"] = "30"
os.environ.pop("OPENAI_API_KEY", None)
os.environ.pop("SECURE_COOKIES", None)

import pytest
from fastapi.testclient import TestClient

from app import db
from app.main import SESSION_COOKIE, app


def pytest_sessionfinish(session, exitstatus):
    for path in (_db_path, _db_path + "-wal", _db_path + "-shm"):
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


@pytest.fixture(scope="session")
def client():
    """Anonymous client. The `with` block runs the startup event (init_db)."""
    with TestClient(app) as c:
        yield c


@pytest.fixture
def user_session(client):
    """A user created directly in the DB with a live session token."""
    user_id = secrets.token_urlsafe(16)
    db.create_user(user_id, "Test Person")
    token = db.create_session(user_id)
    return user_id, token


@pytest.fixture
def auth_client(user_session):
    """A client signed in as the user_session user."""
    _user_id, token = user_session
    with TestClient(app) as c:
        c.cookies.set(SESSION_COOKIE, token)
        yield c

"""The WebAuthn challenge/token bookkeeping, tested without an authenticator."""

import json
import secrets
import time

import pytest

from app import auth, db


def test_stash_and_take_roundtrip():
    token = auth._stash(b"challenge-bytes", "user-1")
    pending = auth._take(token)
    assert pending.challenge == b"challenge-bytes"
    assert pending.user_id == "user-1"
    # A token is single-use.
    assert auth._take(token) is None


def test_expired_challenge_is_pruned():
    token = auth._stash(b"challenge-bytes", "user-1")
    auth._pending[token].expires_at = time.time() - 1
    assert auth._take(token) is None


def test_begin_registration_options_are_well_formed():
    options_json, token = auth.begin_registration("Sam")
    options = json.loads(options_json)
    assert options["rp"]["id"] == "localhost"
    assert options["user"]["displayName"] == "Sam"
    assert options["challenge"]
    assert auth._pending[token].user_id  # a fresh user id was reserved


def test_begin_authentication_options_are_well_formed():
    options_json, token = auth.begin_authentication()
    options = json.loads(options_json)
    assert options["challenge"]
    assert token in auth._pending


def test_complete_registration_expired_token():
    with pytest.raises(ValueError, match="expired"):
        auth.complete_registration(
            token="never-issued", display_name="Sam", credential_json="{}"
        )


def test_complete_authentication_expired_token():
    with pytest.raises(ValueError, match="expired"):
        auth.complete_authentication(token="never-issued", credential_json="{}")


def test_complete_authentication_unknown_credential(client):
    _options, token = auth.begin_authentication()
    credential = json.dumps({"id": "credential-nobody-registered"})
    with pytest.raises(ValueError, match="not registered"):
        auth.complete_authentication(token=token, credential_json=credential)


# --- sessions (db layer) -----------------------------------------------------

def test_session_roundtrip(client):
    user_id = secrets.token_urlsafe(16)
    db.create_user(user_id, "Session Person")
    token = db.create_session(user_id)
    row = db.get_session_user(token)
    assert row["id"] == user_id
    db.delete_session(token)
    assert db.get_session_user(token) is None


def test_expired_session_is_rejected(client):
    user_id = secrets.token_urlsafe(16)
    db.create_user(user_id, "Expired Person")
    token = secrets.token_urlsafe(32)
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at, expires_at) "
            "VALUES (?, ?, ?, ?)",
            (token, user_id, db.now() - 100, db.now() - 1),
        )
    assert db.get_session_user(token) is None


def test_empty_token_is_rejected(client):
    assert db.get_session_user("") is None

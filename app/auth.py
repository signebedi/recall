"""Passkey authentication via WebAuthn.

On an iPhone or iPad a passkey is unlocked with Face ID, Touch ID, or the device
passcode, so there is no password to remember. That matters here: people
recovering from a brain injury should not be asked to memorise or type a
credential on every visit.

This module wraps the `webauthn` (py_webauthn) library. Pending challenges are
held in memory keyed by a short-lived token the client echoes back. That is fine
for a single-process self-hosted deployment; if you run multiple workers, move
the pending store into the database or a shared cache.
"""

from __future__ import annotations

import base64
import secrets
import time
from dataclasses import dataclass
from typing import Optional

from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from . import db
from .config import get_settings

_CHALLENGE_TTL = 300  # seconds


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


@dataclass
class _Pending:
    challenge: bytes
    user_id: str
    expires_at: float
    access_code: str = ""


# token -> pending challenge
_pending: dict[str, _Pending] = {}


def _stash(challenge: bytes, user_id: str, access_code: str = "") -> str:
    _prune()
    token = secrets.token_urlsafe(24)
    _pending[token] = _Pending(challenge, user_id, time.time() + _CHALLENGE_TTL, access_code)
    return token


def _take(token: str) -> Optional[_Pending]:
    _prune()
    return _pending.pop(token, None)


def _prune() -> None:
    now = time.time()
    for key in [k for k, v in _pending.items() if v.expires_at < now]:
        _pending.pop(key, None)


# --- registration --------------------------------------------------------

def begin_registration(display_name: str, access_code: str = "") -> tuple[str, str]:
    """Return (options_json, pending_token) for a brand new passkey.

    The caller has already checked the access code is usable; it is carried in
    the pending entry and consumed when the registration completes."""
    settings = get_settings()
    user_id = secrets.token_urlsafe(16)
    user_handle = user_id.encode("utf-8")

    options = generate_registration_options(
        rp_id=settings.rp_id,
        rp_name=settings.rp_name,
        user_id=user_handle,
        user_name=display_name,
        user_display_name=display_name,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.PREFERRED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
    )
    token = _stash(options.challenge, user_id, access_code)
    return options_to_json(options), token


def complete_registration(token: str, display_name: str, credential_json: str) -> str:
    """Verify the new passkey and persist the user + credential. Returns user_id."""
    settings = get_settings()
    pending = _take(token)
    if pending is None:
        raise ValueError("Your setup session expired. Please start again.")

    verification = verify_registration_response(
        credential=credential_json,
        expected_challenge=pending.challenge,
        expected_origin=settings.origin,
        expected_rp_id=settings.rp_id,
        require_user_verification=False,
    )

    # Consume the one-time code only after the passkey itself verified, so a
    # failed attempt does not burn the code.
    if not db.use_access_code(pending.access_code, pending.user_id):
        raise ValueError("That code no longer works. Please ask for a new one.")

    db.create_user(pending.user_id, display_name or "You")
    db.add_credential(
        cred_id=_b64url(verification.credential_id),
        user_id=pending.user_id,
        public_key=_b64url(verification.credential_public_key),
        sign_count=verification.sign_count,
    )
    return pending.user_id


# --- authentication ------------------------------------------------------

def begin_authentication() -> str:
    """Return options_json for signing in. We omit allowCredentials so the
    device can offer any discoverable passkey it holds for this site."""
    settings = get_settings()
    options = generate_authentication_options(
        rp_id=settings.rp_id,
        user_verification=UserVerificationRequirement.PREFERRED,
    )
    token = _stash(options.challenge, user_id="")
    return options_to_json(options), token


def complete_authentication(token: str, credential_json: str) -> str:
    """Verify the assertion and return the user_id on success."""
    import json

    settings = get_settings()
    pending = _take(token)
    if pending is None:
        raise ValueError("Your sign-in session expired. Please try again.")

    parsed = json.loads(credential_json)
    cred_id = parsed.get("id")
    stored = db.get_credential(cred_id)
    if stored is None:
        raise ValueError("This passkey is not registered on this device.")

    verification = verify_authentication_response(
        credential=credential_json,
        expected_challenge=pending.challenge,
        expected_rp_id=settings.rp_id,
        expected_origin=settings.origin,
        credential_public_key=base64url_to_bytes(stored["public_key"]),
        credential_current_sign_count=stored["sign_count"],
        require_user_verification=False,
    )
    db.update_sign_count(cred_id, verification.new_sign_count)
    return stored["user_id"]

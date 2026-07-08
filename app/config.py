"""Application configuration.

All settings are read from environment variables so nothing sensitive lives in
the codebase. Copy .env.example to .env and fill it in, or export the variables
before launching.
"""

from __future__ import annotations

import ipaddress
import os
from functools import lru_cache
from urllib.parse import urlsplit


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


class Settings:
    # --- General ---
    app_name: str = os.getenv("APP_NAME", "Recall")
    secret_key: str = os.getenv("SECRET_KEY", "change-me-in-production")
    db_path: str = os.getenv("DB_PATH", "recall.db")
    session_days: int = int(os.getenv("SESSION_DAYS", "30"))

    # --- WebAuthn / passkeys ---
    # rp_id is the registrable domain (no scheme, no port). Use "localhost" for
    # local development. For real iOS passkeys this must be a domain served over
    # HTTPS, and origin must match exactly what the browser sends.
    rp_id: str = os.getenv("RP_ID", "localhost")
    rp_name: str = os.getenv("RP_NAME", "Recall")
    origin: str = os.getenv("ORIGIN", "http://localhost:8000")

    # --- OpenAI ---
    openai_api_key: str = os.getenv("OPENAI_API_KEY", "")
    openai_model: str = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

    # --- faster-whisper ---
    # Model size: tiny, base, small, medium, large-v3. "base" is a good balance
    # for a self-hosted CPU box. Larger = more accurate, slower.
    whisper_model: str = os.getenv("WHISPER_MODEL", "base")
    whisper_device: str = os.getenv("WHISPER_DEVICE", "cpu")  # cpu | cuda
    whisper_compute_type: str = os.getenv("WHISPER_COMPUTE_TYPE", "int8")
    whisper_language: str = os.getenv("WHISPER_LANGUAGE", "")  # "" = autodetect

    secure_cookies: bool = _bool("SECURE_COOKIES", origin.startswith("https"))


@lru_cache
def get_settings() -> Settings:
    return Settings()


def configuration_warnings() -> list[str]:
    """Catch the misconfigurations that quietly break this deployment.

    The number one failure mode for a home-server-over-VPN setup is pointing a
    phone at an IP address. WebAuthn refuses IP addresses as the relying-party
    id, and the microphone refuses an untrusted context, so both passkeys and
    recording fail with confusing errors. We surface that at startup instead.
    """
    s = get_settings()
    out: list[str] = []

    try:
        ipaddress.ip_address(s.rp_id.strip("[]"))
        out.append(
            f"RP_ID is an IP address ({s.rp_id}). Passkeys and the microphone "
            "will NOT work over an IP. WebAuthn needs a real hostname. Use a "
            "domain that resolves to the server over your VPN (a Tailscale "
            "MagicDNS name like machine.tailnet.ts.net is ideal) and set RP_ID "
            "and ORIGIN to it."
        )
    except ValueError:
        pass  # good: rp_id is a hostname

    if not s.origin.lower().startswith("https") and s.rp_id != "localhost":
        out.append(
            f"ORIGIN is not https ({s.origin}). Passkeys and the microphone need "
            "a trusted secure context. A self-signed certificate is not enough; "
            "use a real certificate (Tailscale and Let's Encrypt both issue one)."
        )

    # RP_ID must be the ORIGIN's host, or a parent domain of it. If it is not,
    # the browser rejects every passkey with "the requested RP ID did not match
    # the origin" - the most common setup mistake after pointing at an IP.
    host = (urlsplit(s.origin).hostname or "").lower()
    rp = s.rp_id.strip().lower()
    if host and rp and host != rp and not host.endswith("." + rp):
        out.append(
            f"RP_ID ({s.rp_id}) does not match the address in ORIGIN ({s.origin}). "
            "Passkeys fail with 'the requested RP ID did not match the origin' "
            "unless RP_ID is the ORIGIN host, or a parent of it. Set RP_ID to the "
            "hostname in ORIGIN (for Tailscale, your machine.tailnet.ts.net name), "
            "and open the app at that exact address - not an IP, a short name, or "
            "localhost."
        )

    if s.secret_key in {"change-me", "change-me-in-production"}:
        out.append(
            "SECRET_KEY is still the default. Set a random value "
            '(python -c "import secrets; print(secrets.token_urlsafe(48))").'
        )

    return out

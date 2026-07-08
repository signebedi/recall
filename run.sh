#!/usr/bin/env bash
set -euo pipefail

# Load .env if present
if [ -f .env ]; then
  set -a; . ./.env; set +a
fi

# Prefer the project venv so a stray system uvicorn is never picked up
UVICORN=uvicorn
[ -x venv/bin/uvicorn ] && UVICORN=venv/bin/uvicorn

# Behind a TLS-terminating proxy on localhost (Tailscale serve/funnel, Caddy,
# nginx), let uvicorn trust the proxy's forwarded headers so client IPs and the
# request scheme are logged correctly. Set FORWARDED_ALLOW_IPS=127.0.0.1 for
# Tailscale, which always connects to the app from localhost.
EXTRA=()
if [ -n "${FORWARDED_ALLOW_IPS:-}" ]; then
  EXTRA+=(--proxy-headers --forwarded-allow-ips "$FORWARDED_ALLOW_IPS")
fi

# HOST defaults to 0.0.0.0 for direct LAN access. Behind Tailscale set
# HOST=127.0.0.1 so the app is reachable only through the tailnet proxy.
exec "$UVICORN" app.main:app \
  --host "${HOST:-0.0.0.0}" --port "${PORT:-8000}" \
  "${EXTRA[@]}" "$@"

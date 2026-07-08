#!/usr/bin/env bash
set -euo pipefail

# Resolve this script's own directory and work from there, so the app runs the
# same whether launched by hand, by systemd, or by cron - none of which can be
# trusted to set the working directory or PATH we expect.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

# Load .env if present
if [ -f .env ]; then
  set -a; . ./.env; set +a
fi

# Prefer the project venv, by absolute path, so a stray system uvicorn is never
# picked up and systemd's minimal PATH cannot leave us with nothing to run
# (which would fail with a cryptic exit 127).
if [ -x "$HERE/venv/bin/uvicorn" ]; then
  UVICORN=("$HERE/venv/bin/uvicorn")
elif [ -x "$HERE/venv/bin/python" ]; then
  UVICORN=("$HERE/venv/bin/python" -m uvicorn)
elif command -v uvicorn >/dev/null 2>&1; then
  UVICORN=(uvicorn)
else
  echo "run.sh: cannot find uvicorn. Create the project venv first:" >&2
  echo "  python3 -m venv venv && ./venv/bin/pip install -r requirements.txt" >&2
  exit 127
fi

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
exec "${UVICORN[@]}" app.main:app \
  --host "${HOST:-0.0.0.0}" --port "${PORT:-8000}" \
  "${EXTRA[@]}" "$@"

#!/usr/bin/env bash
set -euo pipefail

# Load .env if present
if [ -f .env ]; then
  set -a; . ./.env; set +a
fi

# Prefer the project venv so a stray system uvicorn is never picked up
UVICORN=uvicorn
[ -x venv/bin/uvicorn ] && UVICORN=venv/bin/uvicorn

exec "$UVICORN" app.main:app --host 0.0.0.0 --port "${PORT:-8000}" "$@"

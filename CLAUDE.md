# CLAUDE.md

Recall is a dictation assistant for people recovering from a traumatic brain
injury: speak, transcribe locally with faster-whisper, then turn the transcript
into discussion notes, a to-do list, or an email draft with OpenAI, and hand it
off to Apple Notes. FastAPI backend, single-page vanilla-JS frontend
(`static/`), SQLite, passkey (WebAuthn) authentication — no passwords, because
the intended user should not have to remember or type a credential.

## Working principles

These govern every edit — they matter more than any individual instruction
below:

- **Minimal changes.** Achieve the result with the smallest change to existing
  code. Avoid refactors, renames, and reorganization that the task does not
  require.
- **Read before writing.** Understand the surrounding code and conform to the
  design decisions already made, even where you might have chosen differently.
  New code should be idiomatically indistinguishable from its neighbors.
- **Restrained deviation.** If you see a genuinely better approach than what
  was asked for, you may take it — but show restraint, and avoid introducing
  complexity or new design decisions unnecessarily.
- **Plain language for the end user.** Every string the user can see (API
  `detail` messages, UI text, AI prompts) is written in short, plain sentences
  for someone with a brain injury. Keep that register. No emojis in the UI.
- **Smoke test before delivering.** Exercise what you changed — run the test
  suite, hit the endpoint, or drive the flow — before reporting done.
- **Keep the tests current.** Whenever a feature is added or changed, update
  `tests/` in the same change and make sure the whole suite passes.
- **Schema changes need a migration.** `db.init_db()` uses `CREATE TABLE IF
  NOT EXISTS`, so it never adds columns to existing tables. If you change the
  schema, provide a one-shot `sqlite3` command to migrate an existing
  `recall.db`.

## Running

```bash
python3 -m venv venv && ./venv/bin/pip install -r requirements.txt
./run.sh                      # loads .env if present, serves on :8000
./venv/bin/python -m pytest   # test suite (no OpenAI key or whisper model needed)
```

Configuration is environment variables only (see `.env.example` — copy to
`.env`). The tests set `DB_PATH` to a temp file in `tests/conftest.py` before
the app is imported; `get_settings()` is `lru_cache`d, so environment changes
after first import have no effect.

Two heavy dependencies are deliberately lazy so the app boots (and the suite
runs) without them being usable: faster-whisper loads its model on the first
`/api/transcribe` call, and the OpenAI client is created on the first AI
action. `OPENAI_API_KEY` unset is a supported state — `/api/health` reports it
and the UI degrades.

## Layout

- `app/main.py` — all routes, registered directly on `app` (no APIRouters):
  passkey register/login, `/api/transcribe`, `/api/actions/{kind}`, saved
  items CRUD, `/api/items/{id}/plain` (plain-text endpoint an Apple Shortcut
  fetches to drop into Notes). Session cookie `recall_session`, `current_user`
  dependency guards everything except health/auth.
- `app/config.py` — `Settings` read from env vars, `get_settings()`
  (`lru_cache`d), and `configuration_warnings()` which flags the deployment
  mistakes that quietly break passkeys/microphone (IP-address `RP_ID`,
  non-https `ORIGIN`, default `SECRET_KEY`). Logged at startup.
- `app/db.py` — raw `sqlite3`, one connection per operation via the
  `connect()` context manager (WAL, foreign keys on). Tables: `users`,
  `credentials`, `sessions`, `items`.
- `app/admin.py` — CLI (`python -m app.admin`) for one-time registration
  access codes: `create`, `disable CODE`, `list`. Registration is
  invitation-only; `/api/auth/register/begin` rejects requests without a
  usable code.
- `app/service.py` — CLI (`python -m app.service`) that installs the app as a
  systemd service (`install`/`uninstall`/`status`, system by default or
  `--user`). The generated unit just runs `run.sh`, which loads `.env`, so the
  service uses the same config you tested by hand.
- `app/auth.py` — WebAuthn via `py_webauthn`. Pending challenges live in an
  in-process dict keyed by a short-lived token the client echoes back —
  single-worker only by design; move to the DB if you ever add workers.
- `app/transcription.py` — faster-whisper wrapper, model cached in a module
  global behind a lock.
- `app/ai_actions.py` — the three actions (`notes`, `todo`, `email`) in the
  `ACTIONS` dict, each returning `(title, body)` via one JSON-mode chat call.
- `static/` — `index.html`, `js/app.js`, `css/styles.css`. Mounted at
  `/static`, with `/` serving `index.html` directly.
- `excludes/` — scratch material, gitignored; never treat it as source.

WebAuthn constrains deployment: `RP_ID` must be a real hostname (never an IP)
and, except for `localhost`, the origin must be https with a certificate the
phone trusts — see `.env.example` for the Tailscale/VPN guidance.

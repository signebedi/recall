# Recall

A small dictation assistant for people recovering from a traumatic brain injury.
You speak; the app transcribes what you said with **faster-whisper**, and then
turns it into one of three things with the OpenAI API:

1. **Discussion notes** - cleaned up and organised.
2. **A to-do list** - your spoken tasks as a checklist.
3. **An email** - a polished draft with a subject line.

Each result is handed off to **Apple Notes** and is also kept in a history list
so nothing gets lost.

Sign-in uses **passkeys (WebAuthn)**. On an iPhone or iPad that means Face ID,
Touch ID, or your device passcode. There is no password to remember.

---

## Honest note about "save to Apple Notes"

Apple Notes has **no public server API**. A web server cannot write into a
person's iCloud Notes directly. So the app generates the content and hands it
to Notes the way iOS actually allows, in this order:

1. **Share sheet (default).** The "Save to Apple Notes" button calls the Web
   Share API. iOS shows the share sheet; the person taps **Notes** and the note
   is created with the title and body filled in. This is the most reliable and
   most accessible path, one tap.
2. **Apple Shortcut (optional).** If the share sheet is unavailable, the app
   opens a Shortcut named **"Save to Recall Notes"** (you install it once, see
   below). The Shortcut receives the text and creates the note automatically.
3. **Copy (fallback).** On anything else, the text is copied to the clipboard so
   the person can paste it into a new note.

If you only ever run this on a Mac as a desktop companion, you could also create
notes locally with AppleScript (`osascript`). That does not work for mobile
users hitting a server, which is the audience here, so it is not built in.

### Installing the optional Shortcut

On the iPhone/iPad: open **Shortcuts**, create a new shortcut named exactly
`Save to Recall Notes`, then add two actions:

1. **Receive** text input (from "Quick Actions" / "Share Sheet" and "URLs").
2. **Create Note** with the **Shortcut Input** as its content.

That is the whole shortcut. The app's deep link passes the text in for you.

---

## Setup

Requires Python 3.10+.

```bash
cd tbi-app
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env: set OPENAI_API_KEY, and a random SECRET_KEY
python -c "import secrets; print(secrets.token_urlsafe(48))"   # for SECRET_KEY

./run.sh            # or: uvicorn app.main:app --port 8000
```

Registration is invitation-only. Generate a one-time access code, then open
`http://localhost:8000`, tap **Set up a new passkey**, and type the code in:

```bash
./venv/bin/python -m app.admin create        # prints a 6-character code
./venv/bin/python -m app.admin list          # every code and its status
./venv/bin/python -m app.admin disable CODE  # revoke a code nobody used yet
```

Each code works exactly once and can be disabled at any point before it is
redeemed. A plain-language guide for the end user lives at `/help`, linked
from the bottom of every screen.

The first time you ask for notes / to-do / email, the OpenAI key is used. The
first time you dictate, faster-whisper downloads its model (the `base` model is
small; this happens once).

---

## Running on a home server, reached over a VPN

This is the intended setup: the app runs on a home server, and someone reaches
it from Safari on an iPhone after joining the VPN, over HTTPS.

The one rule that makes or breaks it: **use a hostname, never an IP address.**

WebAuthn refuses an IP address as the relying-party id, and the microphone
refuses an untrusted origin. If your friend loads `https://10.0.0.5`, the page
will look fine but the passkey prompt and the record button will both fail with
confusing errors. So the phone must reach the server by a real name with a real
certificate. The app logs a loud warning at startup if `RP_ID` is an IP.

### Easiest path: Tailscale (you already run it)

Tailscale gives every machine a stable MagicDNS name and can issue a real
certificate, so the phone gets a trusted HTTPS hostname over the tailnet with no
ports exposed to the internet.

On the home server:

```bash
# one-time: serve the local app on the tailnet over https
tailscale serve --bg --https=443 http://127.0.0.1:8000
tailscale serve status        # shows the URL, e.g. https://recall.tailnet-name.ts.net
```

Then in `.env`, point the app at that exact hostname:

```
RP_ID=recall.tailnet-name.ts.net
ORIGIN=https://recall.tailnet-name.ts.net
```

Your friend joins the tailnet (or you share just this node with them), opens
that URL in Safari, sets up a passkey once, and is in. Because the tailnet name
is the same whether at home or away, the passkey keeps working anywhere on the
VPN.

### Keeping it running with systemd

`deploy/recall.service` runs the app as a systemd user service so it survives
reboots and closed terminals. It assumes the checkout is at `~/Code/tbi-app`;
edit the two paths if yours lives elsewhere.

```bash
cp deploy/recall.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now recall
sudo loginctl enable-linger $USER   # keep it running while logged out
```

### Alternative: your own internal domain + Let's Encrypt

If you'd rather use your own domain, give the server a name like
`recall.home.example.com`, resolve it to the server's VPN address through your
VPN's DNS (split-horizon is fine; it never needs to resolve publicly), and get a
certificate with a Let's Encrypt **DNS-01** challenge so no public exposure is
required. Set `RP_ID` and `ORIGIN` to that hostname.

### Behind a reverse proxy

`tailscale serve`, Caddy, or nginx will terminate TLS and forward to uvicorn on
`127.0.0.1:8000`. That is fine: the cookie `Secure` flag and the passkey origin
come from `ORIGIN` in your config, not from the proxied request, so set `ORIGIN`
to the https URL and everything lines up. If you want uvicorn to honour the
proxy's forwarded headers, run it with `--forwarded-allow-ips='127.0.0.1'`.

You do not need to open any ports to the internet, and the app needs no CORS
config because it serves its own frontend from the same origin.

---

## How it is built

```
app/
  config.py         settings from environment
  db.py             SQLite: users, credentials, sessions, items, access_codes
  auth.py           WebAuthn passkey registration + sign-in
  admin.py          CLI: create / disable / list access codes
  transcription.py  faster-whisper wrapper (model loads lazily)
  ai_actions.py     the three OpenAI actions
  main.py           FastAPI routes
static/
  index.html        single-page UI
  css/styles.css    accessible, low-glare styling
  js/app.js         recording, passkeys, actions, Notes handoff
```

The heavy dependencies (faster-whisper, openai) are imported lazily, so the
server boots instantly and you can develop without a GPU or a key loaded.

### API

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/auth/register/begin` `/complete` | create a passkey (needs an access code) |
| POST | `/api/auth/login/begin` `/complete` | sign in with a passkey |
| POST | `/api/auth/logout` | sign out |
| GET | `/api/auth/me` | current user |
| POST | `/api/transcribe` | audio (multipart) -> transcript |
| POST | `/api/actions/{notes\|todo\|email}` | transcript -> result, saved |
| GET | `/api/items` | history |
| GET | `/api/items/{id}` | one item |
| GET | `/api/items/{id}/plain` | plain text (for the Shortcut to fetch) |
| DELETE | `/api/items/{id}` | remove an item |

---

## Accessibility and the design for TBI users

The visual and interaction choices are deliberate, not decorative:

- **One typeface, Atkinson Hyperlegible**, designed for low vision. Using a
  single family throughout keeps visual processing load low.
- **Low-glare palette.** No pure white (avoids glare and eye strain) and no pure
  black (avoids harsh edges). Calm, low-saturation tones. Contrast stays well
  above WCAG AA for text.
- **One step at a time.** Each screen does one job: record, review, choose,
  save. The dictation is shown in an editable box so speech-to-text mistakes can
  be corrected before anything is generated.
- **Large targets and type.** 19px base text, wide line spacing, short line
  length, touch targets at least 60px.
- **Colour is never the only signal.** Every state has a text label
  ("Recording. Tap to stop."), and the recording colour is a calm clay rather
  than an alarming red.
- **Motion is minimal** and fully removed under `prefers-reduced-motion`.
- **Screen-reader support.** Semantic landmarks, an `aria-live` region for status
  updates, focus moved to each new screen's heading, and a visible keyboard
  focus ring throughout.
- **Dark mode** follows the system setting, also low-glare.

---

## Production notes

- Pending passkey challenges are held in memory, which is fine for a single
  worker. If you run multiple workers, move the pending store in `auth.py` into
  the database or a shared cache.
- Sessions are httponly cookies in SQLite; `SECURE_COOKIES` turns on
  automatically when `ORIGIN` is https.
- Run behind a reverse proxy that terminates TLS for real passkey support.

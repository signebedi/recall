/* Recall - client logic.
   Plain JavaScript, no framework, so the whole thing is easy to read and the
   page stays light. The flow is intentionally linear: sign in, record, review,
   pick one action, save. Only one screen shows at a time. */

"use strict";

// ---------- small helpers ----------

const $ = (sel) => document.querySelector(sel);
const views = ["auth", "home", "review", "result", "busy", "history"];

function show(name) {
  for (const v of views) {
    $("#view-" + v).classList.toggle("hidden", v !== name);
  }
  // move focus to the new screen's heading for screen-reader users
  const heading = $("#view-" + name + " h2");
  if (heading) {
    heading.setAttribute("tabindex", "-1");
    heading.focus({ preventScroll: false });
  }
}

function announce(msg) {
  $("#live").textContent = "";
  // a tick later so the change is reliably read out
  setTimeout(() => ($("#live").textContent = msg), 50);
}

function setStatus(el, msg, kind = "info") {
  el.innerHTML = msg
    ? `<div class="status ${kind}" role="${kind === "error" ? "alert" : "status"}">${msg}</div>`
    : "";
  if (msg) announce(msg);
}

function busy(label) {
  $("#busy-label").textContent = label;
  show("busy");
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!res.ok) {
    let detail = "Something went wrong.";
    try { detail = (await res.json()).detail || detail; } catch (e) {}
    const err = new Error(detail);
    err.status = res.status;
    throw err;
  }
  return res;
}

// ---------- WebAuthn (passkey) encoding helpers ----------

function b64urlToBytes(value) {
  const pad = "=".repeat((4 - (value.length % 4)) % 4);
  const base64 = (value + pad).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(base64);
  const bytes = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i++) bytes[i] = raw.charCodeAt(i);
  return bytes;
}

function bytesToB64url(buffer) {
  const bytes = new Uint8Array(buffer);
  let str = "";
  for (const b of bytes) str += String.fromCharCode(b);
  return btoa(str).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
}

function prepCreate(options) {
  options.challenge = b64urlToBytes(options.challenge);
  options.user.id = b64urlToBytes(options.user.id);
  if (options.excludeCredentials) {
    options.excludeCredentials = options.excludeCredentials.map((c) => ({
      ...c, id: b64urlToBytes(c.id),
    }));
  }
  return options;
}

function prepGet(options) {
  options.challenge = b64urlToBytes(options.challenge);
  if (options.allowCredentials) {
    options.allowCredentials = options.allowCredentials.map((c) => ({
      ...c, id: b64urlToBytes(c.id),
    }));
  }
  return options;
}

function createdCredentialJSON(cred) {
  return {
    id: cred.id,
    rawId: bytesToB64url(cred.rawId),
    type: cred.type,
    response: {
      clientDataJSON: bytesToB64url(cred.response.clientDataJSON),
      attestationObject: bytesToB64url(cred.response.attestationObject),
    },
  };
}

function assertedCredentialJSON(cred) {
  return {
    id: cred.id,
    rawId: bytesToB64url(cred.rawId),
    type: cred.type,
    response: {
      clientDataJSON: bytesToB64url(cred.response.clientDataJSON),
      authenticatorData: bytesToB64url(cred.response.authenticatorData),
      signature: bytesToB64url(cred.response.signature),
      userHandle: cred.response.userHandle ? bytesToB64url(cred.response.userHandle) : null,
    },
  };
}

function passkeyProblem() {
  // WebAuthn is only exposed on secure pages, so check that first. Otherwise
  // an http:// page looks like a device with no passkey support.
  if (!window.isSecureContext) {
    return "This connection is not secure, so passkeys are turned off. " +
      "Open the app with an https address.";
  }
  if (window.PublicKeyCredential === undefined || !navigator.credentials) {
    return "This device does not support passkeys.";
  }
  return null;
}

// ---------- auth flows ----------

async function register() {
  const problem = passkeyProblem();
  if (problem) {
    setStatus($("#auth-status"), problem, "error");
    return;
  }
  // Setting up a passkey needs a one-time access code from the admin. The
  // first tap reveals the code box; the second tap submits it.
  const codeBox = $("#register-code");
  const codeInput = $("#access-code");
  if (codeBox.classList.contains("hidden")) {
    codeBox.classList.remove("hidden");
    setStatus($("#auth-status"), "");
    codeInput.focus();
    return;
  }
  const accessCode = codeInput.value.trim().toUpperCase();
  if (accessCode.length !== 6) {
    setStatus($("#auth-status"),
      "Please type the six character code your helper gave you.", "error");
    codeInput.focus();
    return;
  }
  try {
    setStatus($("#auth-status"), "");
    const begin = await (await api("/api/auth/register/begin", {
      method: "POST",
      body: JSON.stringify({ display_name: "You", access_code: accessCode }),
    })).json();

    const options = prepCreate(JSON.parse(begin.options));
    const cred = await navigator.credentials.create({ publicKey: options });

    await api("/api/auth/register/complete", {
      method: "POST",
      body: JSON.stringify({
        token: begin.token,
        display_name: "You",
        credential: createdCredentialJSON(cred),
      }),
    });
    await onSignedIn();
  } catch (err) {
    if (err.name === "NotAllowedError") {
      setStatus($("#auth-status"), "Setup was cancelled. You can try again.", "error");
    } else if (err.name === "SecurityError") {
      setStatus($("#auth-status"),
        "This web address is not set up for passkeys. Please tell your helper.", "error");
    } else {
      setStatus($("#auth-status"), err.message, "error");
    }
  }
}

async function login() {
  const problem = passkeyProblem();
  if (problem) {
    setStatus($("#auth-status"), problem, "error");
    return;
  }
  try {
    setStatus($("#auth-status"), "");
    const begin = await (await api("/api/auth/login/begin", { method: "POST" })).json();

    const options = prepGet(JSON.parse(begin.options));
    const cred = await navigator.credentials.get({ publicKey: options });

    await api("/api/auth/login/complete", {
      method: "POST",
      body: JSON.stringify({
        token: begin.token,
        credential: assertedCredentialJSON(cred),
      }),
    });
    await onSignedIn();
  } catch (err) {
    if (err.name === "NotAllowedError") {
      setStatus($("#auth-status"), "Sign-in was cancelled. You can try again.", "error");
    } else if (err.name === "SecurityError") {
      setStatus($("#auth-status"),
        "This web address is not set up for passkeys. Please tell your helper.", "error");
    } else {
      setStatus($("#auth-status"),
        "Could not sign in. If this is your first time, set up a passkey.", "error");
    }
  }
}

async function signOut() {
  await api("/api/auth/logout", { method: "POST" }).catch(() => {});
  $("#sign-out").classList.add("hidden");
  show("auth");
}

async function onSignedIn() {
  $("#sign-out").classList.remove("hidden");
  show("home");
  announce("Signed in. Ready to record.");
}

// ---------- recording ----------

let mediaRecorder = null;
let chunks = [];
let timerId = null;
let seconds = 0;

function fmt(s) {
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}:${String(r).padStart(2, "0")}`;
}

async function toggleRecord() {
  const btn = $("#record");
  if (btn.dataset.state === "recording") {
    stopRecording();
    return;
  }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    chunks = [];
    mediaRecorder = new MediaRecorder(stream);
    mediaRecorder.ondataavailable = (e) => { if (e.data.size) chunks.push(e.data); };
    mediaRecorder.onstop = () => {
      stream.getTracks().forEach((t) => t.stop());
      handleClip();
    };
    mediaRecorder.start();

    btn.dataset.state = "recording";
    btn.setAttribute("aria-label", "Stop recording");
    $("#record-label").textContent = "Recording. Tap to stop.";
    seconds = 0;
    $("#timer").textContent = fmt(0);
    timerId = setInterval(() => { seconds++; $("#timer").textContent = fmt(seconds); }, 1000);
    announce("Recording started.");
  } catch (err) {
    announce("Microphone is not available. Please allow microphone access.");
    alert("Microphone is not available. Please allow microphone access in your settings.");
  }
}

function stopRecording() {
  const btn = $("#record");
  clearInterval(timerId);
  btn.dataset.state = "idle";
  btn.setAttribute("aria-label", "Start recording");
  $("#record-label").textContent = "Tap to record";
  if (mediaRecorder && mediaRecorder.state !== "inactive") mediaRecorder.stop();
  announce("Recording stopped.");
}

async function handleClip() {
  const blob = new Blob(chunks, { type: "audio/webm" });
  if (!blob.size) { show("home"); return; }

  busy("Listening to what you said");
  try {
    const form = new FormData();
    form.append("audio", blob, "clip.webm");
    const res = await fetch("/api/transcribe", { method: "POST", body: form });
    if (!res.ok) {
      const detail = (await res.json().catch(() => ({}))).detail || "Could not transcribe.";
      throw new Error(detail);
    }
    const data = await res.json();
    $("#transcript").value = data.transcript || "";
    show("review");
    announce("Your words are ready to review.");
  } catch (err) {
    show("home");
    alert(err.message);
  }
}

// ---------- AI actions ----------

let lastResult = null;

const ACTION_LABELS = {
  notes: "Tidying your notes",
  todo: "Building your to-do list",
  email: "Writing your email",
};

async function runAction(kind) {
  const transcript = $("#transcript").value.trim();
  if (!transcript) { alert("There is nothing to work with yet."); return; }

  busy(ACTION_LABELS[kind] || "Working");
  try {
    const res = await (await api("/api/actions/" + kind, {
      method: "POST",
      body: JSON.stringify({ transcript }),
    })).json();
    lastResult = res;
    $("#result-title").textContent = res.title;
    $("#result-body").textContent = res.body;
    setStatus($("#result-status"), "");
    show("result");
    announce(res.title + " is ready.");
  } catch (err) {
    show("review");
    alert(err.message);
  }
}

// ---------- save to Apple Notes ----------

function noteText() {
  if (!lastResult) return "";
  return `${lastResult.title}\n\n${lastResult.body}`;
}

async function saveToNotes() {
  const text = noteText();
  // Best path on iOS: the native share sheet, where "Notes" is one tap away.
  if (navigator.share) {
    try {
      await navigator.share({ title: lastResult.title, text });
      setStatus($("#result-status"), "Choose Notes from the share menu to save it.", "info");
      return;
    } catch (err) {
      if (err.name === "AbortError") return; // user dismissed; not an error
    }
  }
  // Power-user path: a named Apple Shortcut (see the README to install it).
  if (text.length < 1800) {
    window.location.href =
      "shortcuts://run-shortcut?name=Save%20to%20Recall%20Notes&input=text&text=" +
      encodeURIComponent(text);
    setStatus($("#result-status"), "Opening your Shortcut to save it to Notes.", "info");
    return;
  }
  // Fallback everywhere else: copy, then the person pastes into Notes.
  await copyText();
  setStatus($("#result-status"),
    "Copied. Open Notes, make a new note, and paste.", "info");
}

async function copyText() {
  try {
    await navigator.clipboard.writeText(noteText());
    setStatus($("#result-status"), "Copied to the clipboard.", "info");
  } catch (err) {
    setStatus($("#result-status"), "Could not copy automatically. Select the text above.", "error");
  }
}

// ---------- history ----------

async function loadHistory() {
  try {
    const data = await (await api("/api/items")).json();
    const list = $("#history-list");
    if (!data.items.length) {
      list.innerHTML = `<p class="muted">Nothing yet. Make your first note.</p>`;
      return;
    }
    const kindName = { notes: "Notes", todo: "To-do list", email: "Email" };
    list.innerHTML = data.items.map((it) => `
      <div class="history-item">
        <div class="meta">
          <span class="kind">${kindName[it.kind] || it.kind}</span>
          <div class="title">${escapeHtml(it.title)}</div>
        </div>
        <button class="btn small" data-open="${it.id}" type="button">Open</button>
      </div>`).join("");
    list.querySelectorAll("[data-open]").forEach((b) =>
      b.addEventListener("click", () => openHistoryItem(b.dataset.open)));
  } catch (err) {
    $("#history-list").innerHTML = `<p class="status error">Could not load saved items.</p>`;
  }
}

async function openHistoryItem(id) {
  try {
    const it = await (await api("/api/items/" + id)).json();
    lastResult = { id: it.id, kind: it.kind, title: it.title, body: it.body };
    $("#result-title").textContent = it.title;
    $("#result-body").textContent = it.body;
    setStatus($("#result-status"), "");
    show("result");
  } catch (err) {
    alert(err.message);
  }
}

function escapeHtml(s) {
  return s.replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

// ---------- wiring ----------

function wire() {
  $("#btn-login").addEventListener("click", login);
  $("#btn-register").addEventListener("click", register);
  $("#access-code").addEventListener("keydown", (e) => {
    if (e.key === "Enter") register();
  });
  $("#sign-out").addEventListener("click", signOut);

  $("#record").addEventListener("click", toggleRecord);
  $("#record-again").addEventListener("click", () => show("home"));
  $("#btn-new").addEventListener("click", () => show("home"));

  document.querySelectorAll("[data-action]").forEach((b) =>
    b.addEventListener("click", () => runAction(b.dataset.action)));

  $("#btn-save").addEventListener("click", saveToNotes);
  $("#btn-copy").addEventListener("click", copyText);
  $("#btn-done").addEventListener("click", async () => { await loadHistory(); show("history"); });
}

async function start() {
  wire();
  try {
    await api("/api/auth/me");          // already signed in?
    await onSignedIn();
  } catch (err) {
    show("auth");
  }
}

document.addEventListener("DOMContentLoaded", start);

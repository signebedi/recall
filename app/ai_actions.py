"""The three discrete AI actions.

Each takes a raw dictation transcript and returns a (title, body) pair. The
prompts are written for clarity: the output should be easy to read for someone
with a brain injury, so we ask for short sentences, plain language, and obvious
structure. Each action is independent and well defined; nothing is shared
between them except the helper that calls the model.

The model is asked to return JSON so we always get a clean title and body.
"""

from __future__ import annotations

import json
from typing import Tuple

from .config import get_settings

_SYSTEM = (
    "You help a person who is recovering from a traumatic brain injury. "
    "They dictated the following out loud, so the text may ramble, repeat "
    "itself, or contain speech-to-text errors. Always use plain language, "
    "short sentences, and clear structure. Never add information that was not "
    "in the dictation. Always reply with a single JSON object and nothing else."
)


def _client():
    from openai import OpenAI  # lazy import

    settings = get_settings()
    if not settings.openai_api_key:
        raise RuntimeError(
            "OpenAI is not configured. Set OPENAI_API_KEY before using AI actions."
        )
    return OpenAI(api_key=settings.openai_api_key)


def _run(instruction: str, transcript: str) -> Tuple[str, str]:
    settings = get_settings()
    client = _client()
    response = client.chat.completions.create(
        model=settings.openai_model,
        temperature=0.3,
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": _SYSTEM},
            {
                "role": "user",
                "content": (
                    f"{instruction}\n\n"
                    'Return JSON shaped like {"title": "...", "body": "..."}. '
                    "The title is a short label (a few words). The body is the "
                    "finished text.\n\n"
                    f"Dictation:\n{transcript}"
                ),
            },
        ],
    )
    raw = response.choices[0].message.content or "{}"
    data = json.loads(raw)
    title = (data.get("title") or "Untitled").strip()
    body = (data.get("body") or "").strip()
    return title, body


def discussion_notes(transcript: str) -> Tuple[str, str]:
    """Clean dictation into organised discussion notes."""
    instruction = (
        "Turn the dictation into clear discussion notes. Keep every point the "
        "person made, but organise it. Use short headings where helpful and "
        "bullet points for separate ideas. Remove filler, false starts, and "
        "repetition. Do not invent anything."
    )
    return _run(instruction, transcript)


def todo_list(transcript: str) -> Tuple[str, str]:
    """Extract action items into a simple checklist."""
    instruction = (
        "Find every task or action the person mentioned and write them as a "
        "to-do list. Put each task on its own line starting with '- [ ] '. "
        "Keep each task short and start it with a verb. If a task has a date or "
        "time, keep it. Do not add tasks that were not mentioned."
    )
    return _run(instruction, transcript)


def email_draft(transcript: str) -> Tuple[str, str]:
    """Draft a polished email from the dictation."""
    instruction = (
        "Write a clear, polite email based on the dictation. Decide a short, "
        "specific subject line and put it on the first line as 'Subject: ...'. "
        "Then write the email body in short paragraphs. Keep the person's "
        "meaning and any names, dates, or details they gave. If a recipient is "
        "named, address them. Sign off simply. Do not invent facts."
    )
    return _run(instruction, transcript)


ACTIONS = {
    "notes": discussion_notes,
    "todo": todo_list,
    "email": email_draft,
}

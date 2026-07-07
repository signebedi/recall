"""Audio transcription with faster-whisper.

The model is loaded lazily on first use so the app boots instantly and only pays
the model-load cost when someone actually dictates. faster-whisper is imported
inside the function for the same reason: the server can start (and the rest of
the app can be developed and tested) even before the heavy dependency is
installed.
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from threading import Lock
from typing import Optional

from .config import get_settings

_model = None
_lock = Lock()


def _get_model():
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                from faster_whisper import WhisperModel  # lazy import

                settings = get_settings()
                _model = WhisperModel(
                    settings.whisper_model,
                    device=settings.whisper_device,
                    compute_type=settings.whisper_compute_type,
                )
    return _model


def transcribe(audio_bytes: bytes, suffix: str = ".webm") -> str:
    """Transcribe an uploaded audio clip and return plain text.

    Whisper sometimes inserts a leading space; we strip and tidy whitespace so
    the result is clean for the editor and the AI step.
    """
    settings = get_settings()
    model = _get_model()

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
        tmp.write(audio_bytes)
        tmp.flush()
        language: Optional[str] = settings.whisper_language or None
        segments, _info = model.transcribe(
            tmp.name,
            language=language,
            vad_filter=True,  # skip long silences, common with slow speech
            beam_size=5,
        )
        text = " ".join(segment.text.strip() for segment in segments)

    return " ".join(text.split()).strip()

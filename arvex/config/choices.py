"""The allowed values of settings, and the settings whose raw value needs more than a type."""

from __future__ import annotations

import logging

from .env import _env_str

log = logging.getLogger("arvex.config")  # the name these warnings had before the split (#1710)

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
EFFORTS = {"", "low", "medium", "high", "xhigh", "max"}
TTS_MODES = {"auto", "edge", "local"}
TTS_ENGINES = {"edge", "clone"}
# The face designs the page can show; see web/app.js. "contour" is the reference figure.
FACE_DESIGNS = ("contour", "lifelike", "hologram", "jarvis")
# How big the face's text is (#83): "desk" for a monitor, "tv" to read from the sofa. See arvex/skills/face_layout.py.
FACE_LAYOUTS = ("desk", "tv")
NOTES_SOURCES = ("mic", "pc", "both")


def parse_voice_lock(raw: str) -> str:
    """off, actions or all. A typo locks (actions) rather than silently leaving the lock off."""
    value = raw.strip().lower()
    if value in ("", "off", "false", "no", "0"):
        return "off"
    return "all" if value == "all" else "actions"


def _preset(raw: str) -> str:
    """ARVEX_VOICE_PRESET: a preset key, or "none" for the plain ARVEX_LOCAL_VOICE."""
    value = raw.lower()
    return "" if value in {"none", "off"} else value


def _sinhala_voice(raw: str) -> str | None:
    """ARVEX_SINHALA_VOICE: an Edge voice name, or None for "off"/"none"."""
    return None if raw.lower() in {"none", "off"} else raw


def notes_source_from_env() -> str:
    """ARVEX_NOTES_SOURCE: mic, pc or both. Anything else logs one warning and means both."""
    raw = _env_str("ARVEX_NOTES_SOURCE", "both").lower()
    if raw not in NOTES_SOURCES:
        log.warning("ARVEX_NOTES_SOURCE must be mic, pc or both, got %r; using both", raw)
        return "both"
    return raw


NOTES_KEEP_DAYS = 0  # 0: notes are kept until Dilshan deletes them


def notes_keep_days_from_env() -> int:
    """ARVEX_NOTES_KEEP_DAYS (#360): opt-in, days meeting notes are kept before ARVEX deletes them at start-up.
    Unset means 0, keep them until deleted by voice; anything that isn't a whole number of 1 or more logs one
    warning and means 0 too, so a typo never deletes notes."""
    raw = _env_str("ARVEX_NOTES_KEEP_DAYS", "")
    if not raw:
        return NOTES_KEEP_DAYS
    try:
        days = int(raw)
    except ValueError:
        days = 0
    if days < 1:
        log.warning("ARVEX_NOTES_KEEP_DAYS must be a whole number of days, 1 or more, got %r; keeping all notes",
                    raw)
        return NOTES_KEEP_DAYS
    return days


def listen_to_from_env() -> str:
    """ARVEX_LISTEN_TO: enrolled or anyone. Unset means "decide from whether you have enrolled" (main.py).

    Anything else logs one warning and means unset.
    """
    raw = _env_str("ARVEX_LISTEN_TO", "").lower()
    if raw not in ("", "enrolled", "anyone"):
        log.warning("ARVEX_LISTEN_TO must be enrolled or anyone, got %r; deciding from your enrolment", raw)
        return ""
    return raw

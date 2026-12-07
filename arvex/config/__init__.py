"""Settings for ARVEX, read from environment variables (and an optional .env file).

Split by topic (#1710): paths, env (one variable at a time), choices (allowed values), settings
(the Settings dataclass) and from_env (its builder). Every name callers used is re-exported here.
The .env loader stays in this file: tests patch config._env_before_file, and that must be the one it reads.
"""

from __future__ import annotations

import os
from pathlib import Path

from .choices import (
    EFFORTS,
    FACE_DESIGNS,
    FACE_LAYOUTS,
    LOOPBACK_HOSTS,
    NOTES_KEEP_DAYS,
    NOTES_SOURCES,
    TTS_ENGINES,
    TTS_MODES,
    _preset,
    _sinhala_voice,
    listen_to_from_env,
    log,
    notes_keep_days_from_env,
    notes_source_from_env,
    parse_voice_lock,
)
from .env import _env_bool, _env_float, _env_int, _env_str, _parse_value
from .paths import DEFAULT_DB_PATH, DEFAULT_SCREENSHOT_DIR, DEFAULT_VOICE_DIR, PROJECT_ROOT
from .settings import Settings

__all__ = [
    "DEFAULT_DB_PATH", "DEFAULT_SCREENSHOT_DIR", "DEFAULT_VOICE_DIR", "EFFORTS", "FACE_DESIGNS", "FACE_LAYOUTS",
    "LOOPBACK_HOSTS", "NOTES_KEEP_DAYS", "NOTES_SOURCES", "PROJECT_ROOT", "TTS_ENGINES", "TTS_MODES", "Settings",
    "_env_bool", "_env_float", "_env_int", "_env_str", "_parse_value", "_preset", "_sinhala_voice",
    "env_before_file", "listen_to_from_env", "load_env_file", "log", "notes_keep_days_from_env",
    "notes_source_from_env", "parse_voice_lock",
]

# os.environ from before the first .env was read into it, for children that must read .env themselves (#1304).
_env_before_file: dict[str, str] | None = None


def env_before_file() -> dict[str, str]:
    """A copy of os.environ as it was before load_env_file first ran; the live one if it never has."""
    return dict(os.environ if _env_before_file is None else _env_before_file)


def load_env_file(path: Path) -> None:
    """Load KEY=VALUE lines into os.environ. Variables already set (and not empty) win."""
    global _env_before_file
    if _env_before_file is None:
        _env_before_file = dict(os.environ)
    if not path.is_file():
        return
    # utf-8-sig: Notepad may save a byte-order mark that would otherwise corrupt the first key.
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = _parse_value(value.strip())
        if not os.environ.get(key):
            os.environ[key] = value

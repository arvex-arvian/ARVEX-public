"""Where the desk-on-wake settings come from (#1666): the environment defaults and the file saved by voice."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from . import env_float, env_str
from ._desk_wake import DEFAULT_COOLDOWN_MIN, MAX_COOLDOWN_MIN, PRESETS

log = logging.getLogger(__name__)


def env_preset(name: str, default: str) -> str:
    value = env_str(name, default).strip().lower()
    if value in PRESETS:
        return value
    log.warning("%s must be M1 to M4; using %s", name, default.upper())
    return default


def env_cooldown(name: str) -> float:
    """Minutes from the environment, as seconds; a bad or out-of-range value means the 30 minute default."""
    minutes = env_float(name, DEFAULT_COOLDOWN_MIN)
    if not 0 <= minutes <= MAX_COOLDOWN_MIN:
        log.warning("%s must be 0 to %d minutes; using %d", name, MAX_COOLDOWN_MIN, DEFAULT_COOLDOWN_MIN)
        minutes = DEFAULT_COOLDOWN_MIN
    return minutes * 60


def read_saved(path: Path) -> dict[str, Any]:
    """The settings saved by voice; a missing or broken file means "nothing saved". Only the two switches and
    the two presets live here: cooldowns come from the environment, so `_set` rewrites just those four keys
    (a cooldown set by voice later must be added to that write too)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items()
            if (k in ("wake", "sleep") and isinstance(v, bool)) or (k.endswith("_preset") and v in PRESETS)}

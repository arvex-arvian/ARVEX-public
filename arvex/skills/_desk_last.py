"""Where the desk was last sent (#1719 part B): `data/desk_last.json`, `{"v": 1, "state": "m1" | "m4" | "unknown"}`.

There is no height sensor, so this is the only memory of the desk's height. The room show's wake lowers the desk
first unless the last state is `m1` (sitting, from the last sleep show), so the rise is always seen. Anything that
might have left it elsewhere (a voice desk command, a stop mid-move, a move that failed) writes `unknown`.
Both helpers do disk I/O: call them through `asyncio.to_thread`. A disk problem never raises.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Literal

from ..config import PROJECT_ROOT
from ..watch.office_state import save_atomic

log = logging.getLogger(__name__)

LAST_FILE = PROJECT_ROOT / "data" / "desk_last.json"  # tests point this at a temporary folder (conftest.py)
State = Literal["m1", "m4", "unknown"]
_STATES = ("m1", "m4", "unknown")
_lock = threading.Lock()


def read_last(path: Path | None = None) -> State:
    """The last saved state; a missing or broken file is "unknown"."""
    try:
        with _lock:  # Windows refuses to replace a file that is being read, so a save was lost (#1996)
            data = json.loads((path or LAST_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "unknown"
    state = data.get("state") if isinstance(data, dict) else None
    return state if state in _STATES else "unknown"


def save_last(state: State, path: Path | None = None) -> bool:
    """Save `state`; False (and one log line) if it couldn't be written, so the next wake lowers to be safe."""
    if state not in _STATES:
        raise ValueError(f"not a desk state: {state!r}")
    try:
        with _lock:  # a cancelled move's write may still be running in its thread, on the same temp file
            save_atomic(path or LAST_FILE, json.dumps({"v": 1, "state": state}))
        return True
    except OSError as exc:
        log.warning("Couldn't save where the desk is (%s)", type(exc).__name__)
        return False

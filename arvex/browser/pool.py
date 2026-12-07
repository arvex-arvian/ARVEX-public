"""`BrowserPool`: up to three windows of ARVEX's own Chrome, one `BrowserSession` each (#1035).

Re-exports only (#1736), so `from arvex.browser.pool import X` keeps working. The code lives in:

- `pool_lines.py`: limits, window states, spoken lines, `say_list` and `number_word`.
- `window.py`: `BrowserWindow`, `PoolFull` and `WindowConnector`.
- `browser_pool.py`: `BrowserPool`, looking at and opening windows.
- `pool_jobs.py`: background fills, stopping and the one-at-a-time click questions. `confirm` reads
  `CONFIRM_WAIT` from this module at call time, so patch it here.

The skill (`arvex/skills/browser.py`) turns these into tools and voice commands. No Playwright import here.
"""

from __future__ import annotations

from .browser_pool import BrowserPool
from .browser_session import BrowserSession
from .fields import FillReport
from .label import label_text, set_label
from .page import BrowserSite, BrowserUnavailable
from .pool_jobs import log
from .pool_lines import (
    _WORDS,
    ALREADY_OPEN,
    ALREADY_OPEN_HERE,
    BUSY_STATES,
    CLOSED,
    CLOSED_BY_HAND,
    CONFIRM_WAIT,
    COUNT,
    DONE,
    FAILED,
    FILL_STARTED,
    FILLING,
    FINISH_BLANK,
    FINISH_DONE,
    FINISH_FAILED,
    JOB_PREFIX,
    LIMIT,
    MAX_WINDOWS,
    NO_ANSWER,
    NO_BACKGROUND,
    NO_SUCH_WINDOW,
    OPENING,
    READY,
    STILL_FILLING,
    STOP_ALL_THREE,
    STOP_BOTH,
    STOP_ONE,
    STOP_ONE_AFTER,
    STOPPED,
    WAITING_YES,
    WHICH,
    number_word,
    say_list,
)
from .window import BrowserWindow, PoolFull, Position, WindowConnector

__all__ = ["ALREADY_OPEN", "ALREADY_OPEN_HERE", "BUSY_STATES", "CLOSED", "CLOSED_BY_HAND", "CONFIRM_WAIT", "COUNT",
           "DONE", "FAILED", "FILLING", "FILL_STARTED", "FINISH_BLANK", "FINISH_DONE", "FINISH_FAILED", "JOB_PREFIX",
           "LIMIT", "MAX_WINDOWS", "NO_ANSWER", "NO_BACKGROUND", "NO_SUCH_WINDOW", "OPENING", "READY",
           "STILL_FILLING", "STOPPED", "STOP_ALL_THREE", "STOP_BOTH", "STOP_ONE", "STOP_ONE_AFTER", "WAITING_YES",
           "WHICH", "_WORDS", "BrowserPool", "BrowserSession", "BrowserSite", "BrowserUnavailable", "BrowserWindow",
           "FillReport", "PoolFull", "Position", "WindowConnector", "label_text", "log", "number_word", "say_list",
           "set_label"]

"""`BrowserSession`: one page in ARVEX's own Chrome, and the actions on it (#893).

Re-exports only (#1736), so `from arvex.browser.session import X` keeps working. The code lives in:

- `session_lines.py`: time limits, spoken lines and the page-read script `READ_JS`.
- `page.py`: `BrowserUnavailable`, `PageLike`, `BrowserSite`, `PageState`.
- `session_base.py`: attaching to the page, the site guard, abort and close.
- `browser_session.py`: `BrowserSession` and its actions (open, read, fill, select, click, screenshot).
- `connector.py`: `PlaywrightConnector`. Its `new_window` reads `NEW_WINDOW_TIMEOUT` from this module at call
  time, so patch it here.
"""

from __future__ import annotations

from .browser_session import BrowserSession
from .chrome import Chrome, ChromeMissing, forget_port
from .connector import PlaywrightConnector
from .fields import Button, Field, FillReport, find_button, find_by_label, is_captcha_frame
from .label import set_label
from .page import BrowserSite, BrowserUnavailable, Connect, PageLike, PageState, _ref
from .session_base import log
from .session_lines import (
    ACTION_TIMEOUT_MS,
    MAX_TEXT,
    NAV_TIMEOUT_MS,
    NEW_WINDOW_TIMEOUT,
    NO_CHROME,
    NO_PLAYWRIGHT,
    NO_WINDOW,
    NOTHING_OPEN,
    OFF_LIST,
    POPUP,
    READ_JS,
    SLOW,
    STOP_TIMEOUT,
)

__all__ = ["ACTION_TIMEOUT_MS", "MAX_TEXT", "NAV_TIMEOUT_MS", "NEW_WINDOW_TIMEOUT", "NOTHING_OPEN", "NO_CHROME",
           "NO_PLAYWRIGHT", "NO_WINDOW", "OFF_LIST", "POPUP", "READ_JS", "SLOW", "STOP_TIMEOUT", "BrowserSession",
           "BrowserSite", "BrowserUnavailable", "Button", "Chrome", "ChromeMissing", "Connect", "Field", "FillReport",
           "PageLike", "PageState", "PlaywrightConnector", "_ref", "find_button", "find_by_label", "forget_port",
           "is_captcha_frame", "log", "set_label"]

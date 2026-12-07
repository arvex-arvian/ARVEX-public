"""ARVEX's own Chrome window, driven over the DevTools protocol (#893).

ARVEX starts Chrome with a profile of its own and a local debugging port, then fills forms in that
window with Playwright. It never presses keys, moves the mouse or changes which window is in front,
so Dilshan keeps working on his other screens. Nothing here sends a form by itself: buttons that
send, pay, delete or sign up need a yes, and passwords, card numbers, codes and CAPTCHAs are never
typed.

- `fields.py`: pure checks (sensitive fields, risky buttons, matching labels). Most tests live there.
- `chrome.py`: Chrome's lifecycle: find it, build the command line, start it, find its port.
- `session.py`: re-exports `BrowserSession` (one page and the actions on it) and its parts (#1736):
  `session_lines.py`, `page.py`, `session_base.py`, `browser_session.py`, and `connector.py`, where
  Playwright is imported lazily.
- `pool.py`: re-exports `BrowserPool` (up to three windows, one session each, for parallel work, #1035) and its
  parts (#1736): `pool_lines.py`, `window.py`, `browser_pool.py` and `pool_jobs.py`.
- `label.py`: the "ARVEX: <task>" title prefix that marks each window.
"""

from .fields import Field, FillReport, is_harmless_button, is_risky_button, is_sensitive
from .pool import MAX_WINDOWS, BrowserPool, BrowserWindow, PoolFull
from .session import BrowserSession, BrowserSite, BrowserUnavailable

__all__ = ["MAX_WINDOWS", "BrowserPool", "BrowserSession", "BrowserSite", "BrowserUnavailable", "BrowserWindow",
           "Field", "FillReport", "PoolFull", "is_harmless_button", "is_risky_button", "is_sensitive"]

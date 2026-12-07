"""Start the start-up wake show once ARVEX's own windows are up (#1982 test, 23 Nov).

At start-up the show began at 19:11:45 but the face and side screens only opened at 19:11:55-19:12:01, so the sand
was handed to windows that weren't there yet and nobody saw it. The show now waits until at least `MIN_WINDOWS` of
ARVEX's windows are open (face + side screens, found by title), plus `SETTLE` seconds for them to draw, and gives up
waiting after `MAX_WAIT` seconds (it then plays as before). Off Windows nothing can be found, so it starts at once.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import time
from collections.abc import Callable

from ..window_front import arvex_windows

log = logging.getLogger("arvex")

MIN_WINDOWS = 2
WAIT = True  # conftest turns it off: tests must not depend on this PC having ARVEX open
SETTLE = 1.5
MAX_WAIT = 30.0
STEP = 0.5


async def when_windows_up(start: Callable[[], object], windows: Callable[[], list] = arvex_windows,
                          max_wait: float = MAX_WAIT, settle: float = SETTLE, step: float = STEP) -> None:
    if WAIT and (sys.platform == "win32" or windows is not arvex_windows):
        began = time.monotonic()
        while len(windows()) < MIN_WINDOWS:
            if time.monotonic() - began >= max_wait:
                log.info("Room show: ARVEX's windows aren't up after %.0f s; starting the show anyway", max_wait)
                break
            await asyncio.sleep(step)
        else:
            await asyncio.sleep(settle)
    start()

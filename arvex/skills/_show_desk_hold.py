"""Tap, then hold DOWN, for the dark wake (#1996, Dilshan 24 Nov). The rise is one M4, as in his test: DOWN 5 s, about
3 s quiet (`RISE_QUIET`), one M4 sent the desk all the way up. (From a sleeping keypad it takes two.)

The tap wakes the sleeping keypad. A hold is linked presses of at most `PRESS_MS`, each overlapping the next, in bursts
under the bridge's 9 s hold guard with a quiet gap between, so a lost stop never moves the desk more than one press.
Never longer than `MAX_HOLD` seconds of pressing. A stop cancels the task that runs this.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

log = logging.getLogger("arvex.room_show")

TAP_MS = 500
TAP_GAP = 0.7  # from the tap's start to the hold's
PRESS_MS = 2000  # the most one up or down press may ask for
EVERY = 1.8
BURST = 7.6  # one burst of linked presses, tap included, ends within this
GAP = 2.5  # quiet seconds between bursts; the bridge joins presses under 2 s apart into one hold
DOWN_HOLD, MAX_HOLD = 5.0, 20.0
RISE_QUIET = 3.0  # seconds from the end of the last DOWN to the M4
PRESSES = {(b, ms) for b in ("down",) for ms in (TAP_MS, PRESS_MS)}

Press = Callable[[str, int], Awaitable[bool]]


async def tap_hold(press: Press, button: str, seconds: float, clock: Callable[[], float],
                   sleep: Callable[[float], Awaitable[object]]) -> bool:
    """Tap `button`, then hold it for about `seconds` of pressing. False when two presses in a row are refused."""
    burst = sent = clock()
    if not await press(button, TAP_MS):
        return False
    await sleep(max(0.0, sent + TAP_GAP - clock()))
    left, misses, presses = min(seconds, MAX_HOLD), 0, 0
    press_s = PRESS_MS / 1000
    while left > 0:
        if clock() - burst + press_s > BURST:
            await sleep(max(0.0, sent + press_s + GAP - clock()))
            burst = clock()
        sent = clock()
        if not await press(button, PRESS_MS):
            misses += 1
            if misses >= 2:
                return False
            await sleep(max(0.0, sent + press_s + GAP - clock()))
            burst = clock()
            continue
        misses, presses, left = 0, presses + 1, left - EVERY
        await sleep(max(0.0, sent + EVERY - clock()))
    await sleep(max(0.0, sent + press_s - clock()))  # the last press ends
    log.info("Room show: held the desk %s (%d presses)", button, presses)
    return True

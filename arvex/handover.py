"""Announce before taking the mouse or keyboard, then hand it back (#1037).

When ARVEX must drive the real mouse or keyboard itself (a native app or an OS dialog that background automation
can't reach, #1035), it never asks Dilshan to click. Instead, every such step runs inside `Handover.take(reason)`:

- **Before:** ARVEX says "Sir, I need to control the screen for <reason>, please stay away for 5 seconds." and the
  face shows a countdown card (`{"type": "handover", "on": true, ...}`). It starts only after the countdown has run
  out and the mouse and keyboard have been still for `IDLE_SECONDS`, so it never fights him. If he is still busy
  after `MAX_WAIT`, it doesn't touch the screen at all and the step ends with `HandoverStopped`.
- **During:** the step calls `turn.check()` between its own inputs. If he moved the mouse or typed since ARVEX's last
  own input, ARVEX asks "Shall I carry on?" and goes on only after a plain yes; a no, a stop, anything unclear or no
  answer within `ANSWER_TIMEOUT` ends the step with `HandoverStopped`, and nothing more is sent.
- **After** (always, even when the step fails or is stopped): the mouse goes back where it was, focus goes back to
  his window, the card goes away and ARVEX says "OK sir, continue." A stop is re-raised after that, so the caller
  knows the step didn't finish. Only one handover runs at a time.

The safety tiers don't change: a step that sends, pays, deletes or signs in still needs his spoken yes before it
starts. The Windows calls live in `handover_windows.py`; tests pass fakes, so no real input is ever sent by them.
With the assistant (#2134), the take runs inside its question window (`window`), so these lines are spoken and Escape
or "stop" reach the step (`stopped`, read by `turn.check()`).
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AbstractAsyncContextManager, AsyncExitStack, asynccontextmanager
from typing import Any, Protocol

log = logging.getLogger(__name__)

STAY_AWAY_SECONDS = 5
IDLE_SECONDS = 1.0  # his mouse and keyboard still at least this long before ARVEX starts
MAX_WAIT = 30.0  # still busy after this: ARVEX leaves the screen alone and stops
ANSWER_TIMEOUT = 10.0  # no answer to "Shall I carry on?" within this counts as no
POLL = 0.1
ANNOUNCE = "Sir, I need to control the screen for {reason}, please stay away for {seconds} seconds."
CARRY_ON = "You moved the mouse or typed. Shall I carry on?"
HAND_BACK = "OK sir, continue."
STOPPED = "Stopped. The screen is yours."
BUSY = "You're busy, sir. I'll leave the screen alone for now."
_YES = {"yes", "yeah", "yes please", "carry on", "go ahead", "continue", "ok", "okay"}
_NO = {"no", "not", "don't", "dont", "nope", "nah", "stop", "wait", "cancel", "hold", "hang", "leave", "later", "never",
       "pause", "won't", "wont", "can't", "cant", "shouldn't", "shouldnt"}
_YES_WORDS = {word for phrase in _YES for word in phrase.split()} | {"sir"}


class HandoverStopped(Exception):
    """He moved in and didn't say carry on, said stop, or stayed busy: the step must end and send nothing more."""


def is_yes(answer: str) -> bool:
    """Only a plain yes counts; any no, stop or wait word anywhere makes it a no, and so does any word that isn't a
    yes-word ("yes sir, carry on" is a yes, "yeah, one sec" is not)."""
    words = re.sub(r"[^a-z' ]", " ", answer.lower().replace("’", "'")).split()
    if not words or any(word in _NO for word in words):
        return False
    return " ".join(words) in _YES or (words[0] in ("yes", "yeah") and set(words) <= _YES_WORDS)


class Desktop(Protocol):
    def idle_seconds(self) -> float: ...  # since his last mouse or keyboard input (ARVEX's own inputs count too)
    def cursor(self) -> tuple[int, int]: ...
    def set_cursor(self, at: tuple[int, int]) -> None: ...
    def foreground(self) -> int: ...
    def set_foreground(self, hwnd: int) -> None: ...


class Turn:
    """What a step holds while it has the screen: tell it after each own input, check before the next."""

    def __init__(self, desktop: Desktop, ask: Callable[[str], Awaitable[str]], clock: Callable[[], float],
                 stopped: Callable[[], bool] | None = None) -> None:
        self._desktop, self._ask, self._clock, self._stopped = desktop, ask, clock, stopped
        self._own_at = clock()

    def sent(self) -> None:
        """Call right after ARVEX's own click or key: input from now on, until the next one, is his."""
        self._own_at = self._clock()

    async def check(self) -> None:
        """Raises HandoverStopped on Escape or "stop" (#2134), or unless he left the screen alone since ARVEX's last
        input, or said carry on."""
        if self._stopped is not None and self._stopped():
            raise HandoverStopped("stop")
        if self._desktop.idle_seconds() + 0.05 >= self._clock() - self._own_at:
            return  # the last input anywhere was ARVEX's own
        try:
            answer = await asyncio.wait_for(self._ask(CARRY_ON), ANSWER_TIMEOUT) or ""
        except Exception as exc:  # noqa: BLE001 - no answer (timeout, mic error) is a no
            raise HandoverStopped(type(exc).__name__) from exc
        if not is_yes(answer):
            raise HandoverStopped("not a yes")
        self._own_at = self._clock()


class Handover:
    def __init__(self, desktop: Desktop, say: Callable[[str], Awaitable[Any]], ask: Callable[[str], Awaitable[str]],
                 show: Callable[[dict], Awaitable[Any]], *, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep,
                 window: Callable[[], AbstractAsyncContextManager] | None = None,
                 stopped: Callable[[], bool] | None = None) -> None:
        self._desktop, self._say, self._ask, self._show = desktop, say, ask, show
        self._clock, self._sleep, self._window, self._stopped = clock, sleep, window, stopped
        self._lock = asyncio.Lock()

    async def _wait_until_still(self, announced: float) -> None:
        """Wait for the countdown to run out and a still desk; raises HandoverStopped if he stays busy."""
        while self._clock() - announced < STAY_AWAY_SECONDS or self._desktop.idle_seconds() < IDLE_SECONDS:
            if self._clock() - announced >= MAX_WAIT:
                raise HandoverStopped("still busy")
            await self._sleep(POLL)

    async def _quietly(self, what: str, call: Callable[[], Awaitable[Any]]) -> None:
        try:
            await call()
        except Exception as exc:  # noqa: BLE001 - handing back must finish even if the face or voice can't
            log.warning("Couldn't %s while handing back (%s)", what, type(exc).__name__)

    @asynccontextmanager
    async def take(self, reason: str) -> AsyncIterator[Turn]:
        """Announce, wait for a still desk, hand the step a Turn, and always hand back. Re-raises HandoverStopped."""
        reason = " ".join(str(reason).split())[:80] or "a step"
        async with self._lock, AsyncExitStack() as stack:
            if self._window is not None:  # the assistant's question window (#2134): lines spoken, Escape comes here
                await stack.enter_async_context(self._window())
            announced = self._clock()
            await self._show({"type": "handover", "on": True, "reason": reason, "seconds": STAY_AWAY_SECONDS})
            await self._say(ANNOUNCE.format(reason=reason, seconds=STAY_AWAY_SECONDS))
            line, started = HAND_BACK, False
            try:
                await self._wait_until_still(announced)
                # Read after the wait: he may have switched windows during the countdown, and that's where he goes back.
                cursor, window = self._desktop.cursor(), self._desktop.foreground()
                started = True
                yield Turn(self._desktop, self._ask, self._clock, self._stopped)
            except HandoverStopped:
                line = STOPPED if started else BUSY
                log.info("Handover stopped (%s)", "by the owner" if started else "he stayed busy")
                raise
            finally:
                for put_back in (lambda: self._desktop.set_cursor(cursor),
                                 lambda: self._desktop.set_foreground(window)) if started else ():
                    try:
                        put_back()
                    except Exception as exc:  # noqa: BLE001 - handing back must finish even if one part can't
                        log.warning("Couldn't put the screen back as it was (%s)", type(exc).__name__)
                await self._quietly("hide the card", lambda: self._show({"type": "handover", "on": False}))
                await self._quietly("say the hand-back", lambda: self._say(line))

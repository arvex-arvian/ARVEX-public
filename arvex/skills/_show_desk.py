"""The desk part of the room show (#1719 part B): wake lifts the desk to standing (M4), sleep sends it to sitting (M1).

`ShowDesk` is the only code that moves the desk for the show. It uses the desk skill's one bridge client
(`DeskSkill.bridge`, looked up at each move), so there is one address check and one `/stop`. Hard limits: the
show only ever sends DOWN for `LOWER_PRESS_MS` and `PRESET_MS` taps of M1 and M4 (the firmware's own tap length, so
no preset is saved), and tap and hold UP or DOWN for the dark wake (`_show_desk_hold`); never `save`, M2 or M3. Each
press goes to the action log as `desk_press`.

Wake: unless `data/desk_last.json` says `m1`, it first lowers the desk with DOWN presses every `LOWER_EVERY` s, in
bursts under the bridge's hold limit (#1977), for at most `LOWER_FOR` s, then moves to M4.
Sleep moves to M1. A preset move is two taps 1 s apart (`press_preset`): the first only wakes the keypad (#1945).
A stop (`halt`) is never gated, and a press still in flight gets a second `/stop` just after.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from .. import lifeline
from ..tools import Tier
from ..tools.policy import Verdict
from . import SkillContext, env_bool
from ._desk_bridge import PRESET_MS, press_preset
from ._desk_last import read_last, save_last
from ._show_desk_hold import DOWN_HOLD, PRESSES, RISE_QUIET, tap_hold
from ._show_desk_remote import remote_halt, remote_move
from ._show_desk_rules import why_not
from .desk import DeskPressTool

log = logging.getLogger("arvex.room_show")

LOWER_PRESS_MS = 2000  # one DOWN press while lowering (#2008: longer, so fewer relay clicks); 2 s is the cap
LOWER_EVERY = 1.8  # seconds from one DOWN press to the next, by the clock, not after the answer
LOWER_FOR = 30.0  # the most lowering may take; no height sensor. #2008: his M4-to-bottom time + 3 s once timed, max 30
SETTLE = 2.5  # after the last DOWN ends, before M4: the control box ignores a press during its soft stop (#1977)
LOWER_BURST = 7.6  # #1977: one burst of overlapping DOWN presses ends within this; the bridge refuses holds over 9 s
BURST_GAP = 2.5  # quiet seconds between bursts; the bridge joins presses under 2 s apart into one hold
SHOW_PRESET_GAP = 1.0  # #1977: like the handset double-click; at 2.5 s the keypad fell back asleep before the 2nd
FOLLOW_UP_STOP = 0.3  # a press in flight at a stop gets a second /stop this long after the first
STOP_WINDOW = 30.0  # after a show press a plain "stop" still stops the desk: a preset travel takes about 20 s
SHOW_PRESET_MS = PRESET_MS  # #1977: one M1/M4 click (the firmware pulses M buttons 500 ms whatever is asked)
UNLOCK_UP_MS = 1200  # #1977: the UP press after the bottom, before M4
_PRESSES = {("down", LOWER_PRESS_MS), ("up", UNLOCK_UP_MS), ("m1", SHOW_PRESET_MS), ("m4", SHOW_PRESET_MS)} | PRESSES


class ShowDesk:
    def __init__(self, ctx: SkillContext, last_file: Path | None = None, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep) -> None:
        self._ctx, self._last_file, self._clock, self._sleep = ctx, last_file, clock, sleep
        self._tool = DeskPressTool()
        self._moving = False
        self._pressing = False  # a press was sent and not answered; a stop's halt() reads it before move() clears it
        self._last_press: float | None = None
        self.follow_up: asyncio.Task | None = None  # the second /stop, kept so it isn't lost
        self.peer: Any = None  # the desk's laptop over the signed link, when this one has no desk (#2135)

    def busy(self) -> bool:
        """A show move is running, or its last press was less than STOP_WINDOW ago (a preset may still travel)."""
        return self._moving or (self._last_press is not None and self._clock() - self._last_press < STOP_WINDOW)

    async def move(self, show: str, at_bottom: Callable[[], None] | None = None) -> None:
        """One show's desk part. Cancellable at any await; a cancel leaves `desk_last.json` "unknown"."""
        bridge, brain = self._parts()
        if bridge is None and self.peer is not None:
            return await remote_move(self, show, brain, self._tool)
        why = why_not(bridge, brain, self._tool)
        if why:
            log.info("Room show: desk part skipped (%s)", why)
            return
        self._moving = True
        try:
            last = await asyncio.to_thread(read_last, self._last_file)
            await asyncio.to_thread(save_last, "unknown", self._last_file)  # until this move has ended well
            if show == "sleep":
                done, end = await self._preset(bridge, brain, "m1"), "m1"
            elif at_bottom is not None:  # the dark wake (#1996)
                done, end = await self._dark_move(bridge, brain, at_bottom), "m4"
            else:
                low = last == "m1"
                done = low or (await self._lower(bridge, brain) and await self._nudge_up(bridge, brain))
                done, end = done and await self._preset(bridge, brain, "m4"), "m4"
            if done:
                await asyncio.to_thread(save_last, end, self._last_file)
            else:
                log.warning("Room show: desk part ended early (the bridge didn't take a press, or tools paused)")
        finally:  # a stop's halt() has already read `_pressing` by now; a cancel by a new show or a desk command
            self._moving = self._pressing = False  # must not leave it set for the next, unrelated stop

    async def halt(self) -> bool:
        """Send /stop now (never gated). True when the bridge answered 200."""
        in_flight, self._pressing, last, self._last_press = self._pressing, False, self._last_press, None
        bridge, brain = self._parts()
        if bridge is None:
            return await remote_halt(self) if self.peer is not None else False
        ok = await bridge.stop()
        if not ok:
            self._last_press = last  # the next "stop" still counts as the desk's
        if in_flight or not ok:  # the bridge may still act on that press after this /stop: stop again, just after
            self.follow_up = asyncio.create_task(self._stop_again(bridge), name="arvex-room-show-stop-again")
        await self._log(brain, "stop", None, ok, "room show: stopped" if ok else "room show: bridge unreachable")
        await asyncio.to_thread(save_last, "unknown", self._last_file)
        return ok

    async def _dark_move(self, bridge, brain, at_bottom: Callable[[], None]) -> bool:
        async def press(button: str, ms: int) -> bool:
            return await self._press(bridge, brain, button, ms)

        if not await tap_hold(press, "down", DOWN_HOLD, self._clock, self._sleep):
            return False
        await self._sleep(SETTLE)  # the control box ignores a press during its soft stop
        at_bottom()
        await self._sleep(RISE_QUIET - SETTLE)  # in all 3 s after the last DOWN: the keypad is still awake
        return await self._press(bridge, brain, "m4", SHOW_PRESET_MS)  # one tap; a second may stop the rise

    async def _lower(self, bridge, brain) -> bool:
        """DOWN in bursts (#1977): overlapping presses for up to LOWER_BURST s, then BURST_GAP s quiet, so the
        bridge's 9 s hold guard never trips; a refused press (its 423) only ends that burst; two in a row: give up."""
        press_s = LOWER_PRESS_MS / 1000
        start = burst = sent = self._clock()
        presses = misses = 0
        while self._clock() - start + press_s <= LOWER_FOR:
            if self._clock() - burst + press_s > LOWER_BURST:
                await self._sleep(max(0.0, sent + press_s + BURST_GAP - self._clock()))
                burst = self._clock()
                continue
            sent = self._clock()
            if not await self._press(bridge, brain, "down", LOWER_PRESS_MS):
                misses += 1
                if misses >= 2:
                    return False
                await self._sleep(max(0.0, sent + press_s + BURST_GAP - self._clock()))
                burst = self._clock()
                continue
            presses, misses = presses + 1, 0
            await self._sleep(max(0.0, sent + LOWER_EVERY - self._clock()))
        await self._sleep(max(0.0, sent + press_s + SETTLE - self._clock()))  # the last DOWN ends
        log.info("Room show: lowered the desk (%d presses, %.1f s)", presses, sent + press_s - start if presses else 0)
        return True

    async def _nudge_up(self, bridge, brain) -> bool:
        """One short UP after the bottom, then a pause (#1977): right after lowering the control box ignored the M4
        clicks, though his handset's M4 worked; a direction press first takes it out of its bottom-limit state."""
        if not await self._press(bridge, brain, "up", UNLOCK_UP_MS):
            return False
        await self._sleep(UNLOCK_UP_MS / 1000 + SETTLE)
        return True

    async def _preset(self, bridge, brain, button: str) -> bool:
        """Wake tap, then the preset tap. A stop cancels this task, so a stop in the gap sends no second tap."""
        return await press_preset(lambda b, ms: self._press(bridge, brain, b, ms), button, gap=SHOW_PRESET_GAP,
                                  ms=SHOW_PRESET_MS, clock=self._clock, sleep=self._sleep)

    async def _press(self, bridge, brain, button: str, ms: int | None) -> bool:
        if (button, ms) not in _PRESSES:
            raise ValueError(f"the room show never presses {button} ({ms} ms)")
        pause = getattr(brain, "pause", None)
        if pause is not None and pause.paused:  # the kill switch paused tools while this show was running
            return False
        self._last_press = self._clock()  # before sending, so a stop said while it is sent still counts
        self._pressing = True
        ok = await bridge.press(button, ms)
        self._pressing = False
        await self._log(brain, button, ms, ok, "room show" if ok else "room show: bridge unreachable")
        return ok

    async def _log(self, brain, button: str, ms: int | None, ok: bool, result: str) -> None:
        policy = getattr(brain, "policy", None)
        if policy is not None:
            await policy.finish(self._tool, {"button": button, "ms": ms}, Verdict(True, Tier.SAFE), ok, result)

    async def _stop_again(self, bridge) -> None:
        with contextlib.suppress(Exception):  # the bridge logs its own failures; extra stops are always safe
            for _ in range(3):  # a busy bridge may take a few seconds to answer
                await self._sleep(FOLLOW_UP_STOP)
                if await bridge.stop():
                    return

    def _parts(self) -> tuple[Any, Any]:
        assistant = getattr(self._ctx, "assistant", None)
        skills = getattr(assistant, "skills", None) or ()
        desk = next((s for s in skills if getattr(s, "name", "") == "desk"), None)
        return getattr(desk, "bridge", None), getattr(assistant, "brain", None)


def attended_start() -> bool:
    """Whether this start-up may move the desk: not a phone start (#2001) or a possible lifeguard restart (#979)."""
    ended = lifeline.previous_exit()
    remote = env_bool("ARVEX_UNATTENDED_START", False)  # set by the starter: nobody may be at the desk
    kept = env_bool("ARVEX_KEEP_RUNNING", False) and ended in (lifeline.CLOSED, lifeline.RUNNING)
    if remote or kept or ended == lifeline.CRASHED:
        log.info("Room show: the desk stays put this start (a phone start, or a restart; the last run %s)", ended)
        return False
    return True

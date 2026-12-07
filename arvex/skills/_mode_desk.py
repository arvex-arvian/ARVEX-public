"""Game mode's desk part (#1944): one preset move (M2 for game mode), as a wake tap then the preset tap 1 s later
(`press_preset`, #1945), on the desk skill's one bridge.

`ModeDesk.start` runs the move as its own task, so the screens never wait for it and it never waits for them. It
moves only when the room show could (`_show_desk_rules.why_not`: `ARVEX_DESK_URL` set, tools not paused, `desk_press`
allowed) and the voice lock lets a preset through, as for "desk preset 2"; else it sends nothing at all. Only
`m1`..`m4` taps of `PRESET_MS`, never `save`, `up` or `down`. A show desk move still running is stopped first.
`halt` (any stop, the Stop button, the kill switch) cancels the move, so a stop in the 1 s gap means no second
tap, and sends /stop. Every press and stop goes to the action log as `desk_press`.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from ..modes import PRESETS
from ..tools import Tier
from ..tools.policy import Verdict
from . import SkillContext
from ._desk_bridge import PRESET_MS, press_preset
from ._desk_last import save_last
from ._show_desk import STOP_WINDOW
from ._show_desk_rules import why_not
from ._show_room import room_show_of
from .desk import DeskPressTool

log = logging.getLogger("arvex.game_mode")


class ModeDesk:
    def __init__(self, ctx: SkillContext, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep) -> None:
        self._ctx, self._clock, self._sleep = ctx, clock, sleep
        self._tool = DeskPressTool()
        self._task: asyncio.Task | None = None
        self._last_press: float | None = None

    def owner(self) -> bool:
        """This PC has the desk bridge (`ARVEX_DESK_URL`), so only it ever taps the desk."""
        return self._parts()[0] is not None

    def voice_allows(self, speaker: Any) -> bool:
        """The voice lock lets a desk preset through for `speaker`, as for "desk preset 2"."""
        policy = getattr(self._parts()[1], "policy", None)
        return policy is not None and policy.speaker_allows(Tier.CONFIRM, speaker)

    def start(self, button: str, speaker: Any, began: float, voice_checked: bool = False) -> asyncio.Task | None:
        """Start the move to `button` now; None (and nothing sent) when the desk may not move. `voice_checked`: the
        other laptop heard it and its voice lock let the press through (#1944 part 2)."""
        if button not in PRESETS:
            raise ValueError(f"game mode never presses {button}")
        bridge, brain = self._parts()
        why = why_not(bridge, brain, self._tool)
        if not why and not voice_checked and not brain.policy.speaker_allows(Tier.CONFIRM, speaker):
            why = "the voice lock didn't know the voice"
        if why:
            log.info("Game mode: the desk stays put (%s)", why)
            return None
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = asyncio.create_task(self._move(bridge, brain, button, began), name="arvex-game-mode-desk")
        self._task.add_done_callback(_log_failure)
        return self._task

    def busy(self) -> bool:
        moving = self._task is not None and not self._task.done()
        return moving or (self._last_press is not None and self._clock() - self._last_press < STOP_WINDOW)

    async def halt(self) -> bool | None:
        """Cancel the move and /stop. None when the desk wasn't moving for game mode, else whether the bridge
        took the stop."""
        if not self.busy():
            return None
        task, self._task, self._last_press = self._task, None, None
        if task is not None and not task.done():
            task.cancel()  # in the gap between the taps: no second tap
        bridge, brain = self._parts()
        if bridge is None:
            return False
        ok = await bridge.stop()
        await self._log(brain, "stop", None, ok, "game mode: stopped" if ok else "game mode: bridge unreachable")
        await asyncio.to_thread(save_last, "unknown")  # stopped somewhere between: the next wake lowers it first
        return ok

    async def close(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()

    async def _move(self, bridge: Any, brain: Any, button: str, began: float) -> None:
        show = room_show_of(getattr(getattr(self._ctx, "assistant", None), "skills", None))
        if show is not None and show.desk.busy():
            await show.stop_desk()  # a wake show's move ends before game mode's taps
        first = True

        async def press(b: str, ms: int | None) -> bool:
            nonlocal first
            if first:
                log.info("Game mode: first desk press %d ms after the command", (time.perf_counter() - began) * 1000)
                first = False
            return await self._press(bridge, brain, b, ms)

        pause = getattr(brain, "pause", None)
        ok = await press_preset(press, button, lambda: pause is not None and pause.paused, self._clock, self._sleep)
        await asyncio.to_thread(save_last, "unknown")  # so the room show's next wake lowers it first
        log.info("Game mode: desk to %s %s", button.upper(), "sent" if ok else "not finished")

    async def _press(self, bridge: Any, brain: Any, button: str, ms: int | None) -> bool:
        if button not in PRESETS or ms != PRESET_MS:
            raise ValueError(f"game mode never presses {button} ({ms} ms)")
        self._last_press = self._clock()  # before sending, so a stop said while it is sent still counts
        ok = await bridge.press(button, ms)
        # shielded: a stop right after the press still logs the press that went out
        await asyncio.shield(self._log(brain, button, ms, ok, "game mode" if ok else "game mode: bridge unreachable"))
        return ok

    async def _log(self, brain: Any, button: str, ms: int | None, ok: bool, result: str) -> None:
        policy = getattr(brain, "policy", None)
        if policy is not None:
            await policy.finish(self._tool, {"button": button, "ms": ms}, Verdict(True, Tier.SAFE), ok, result)

    def _parts(self) -> tuple[Any, Any]:
        assistant = getattr(self._ctx, "assistant", None)
        skills = getattr(assistant, "skills", None) or ()
        desk = next((s for s in skills if getattr(s, "name", "") == "desk"), None)
        return getattr(desk, "bridge", None), getattr(assistant, "brain", None)


def _log_failure(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        log.warning("Game mode: the desk move failed (%s)", type(task.exception()).__name__)

"""The standing desk by voice (#1664): "desk up", "standing desk", "desk preset 2", and "stop" that always works.

ARVEX calls the desk bridge on PRIVATE (`ARVEX_DESK_URL`, see `_desk_bridge.py`), which drives the desk's ESP32.
Only an exact command at the PC moves the desk: Claude has no desk tool, a guest voice or an unsure turn never
reaches a skill, a phone ask is refused (it can still stop it), and "desk" without one clear action only asks
"Up, down, sitting or standing?".

Stopping goes ahead of everything (`stop_now`, called by the assistant on the raw words before the heard check,
the TTS, the skills or Claude): "stop", "halt" or the Stop button within `STOP_WINDOW` seconds of a desk
command, or "desk stop" at any time. Outside that window a plain "stop" does what it always did.
Every press and stop goes to the action log through the permission gate, as `desk_press` (SAFE: the spoken
command is the yes, and the firmware caps every press at 8 s).
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

from ..tools import Tier, Tool, ToolContext, ToolResult
from ..tools.policy import Verdict
from . import Skill, SkillContext, env_str
from ._desk_bridge import PRESET_MS, DeskBridge, allowed_url, press_preset
from ._desk_last import save_last
from ._desk_words import DeskAction, desk_command, desk_stop_words
from ._show_room import room_show_of

log = logging.getLogger(__name__)

STOP_WINDOW = 10.0  # seconds after a desk command in which a plain "stop" stops the desk
NOT_SET = "The desk isn't set up yet."
WHICH = "Up, down, sitting or standing?"
UNREACHABLE = "I can't reach the desk."
STOPPED = "Stopped."
PAUSED = "My tools are paused, so I've left the desk alone."
SWITCHED_OFF = "Desk control is switched off."
LEFT_ALONE = "Okay, I've left the desk alone."
NO_GATE = "I can't do that just now."
AT_THE_PC = "I only move the desk when you ask me at the PC."
NOT_YOUR_VOICE = "I'm not sure that was you, so I've left the desk alone."


class DeskPressTool(Tool):
    """Only for the gate and the action log: never registered with the brain, so Claude can't move the desk."""

    name = "desk_press"
    description = "Press a button on the standing desk."
    tier = Tier.SAFE
    untrusted = False

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        raise NotImplementedError("the desk skill calls the bridge itself")


class DeskSkill(Skill):
    name = "desk"
    order = 40  # before web (90) and apps (100)
    needs_speaker = True  # the gate gets this turn's voice lock verdict, as for the TV

    def __init__(self, bridge: DeskBridge | None = None, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep) -> None:
        self.bridge = bridge
        self._clock, self._sleep = clock, sleep  # for the gap between a preset's two presses
        self._tool = DeskPressTool()
        self._ctx: SkillContext | None = None
        self._last_press: float | None = None  # time.monotonic() of the last desk command sent
        self._stop_cut_off: float | None = None  # when a /stop that never got its answer was sent
        self._stops = 0  # /stop calls so far: one in a preset's gap means no second press

    def setup(self, ctx: SkillContext) -> bool:
        """Always on, so desk phrases get "The desk isn't set up yet." when there is no (allowed) bridge."""
        self._ctx = ctx
        if self.bridge is None:
            raw, key = env_str("ARVEX_DESK_URL", ""), env_str("ARVEX_DESK_KEY", "").strip()
            base = allowed_url(raw, keyed=len(key) >= 16) if raw else None
            if raw and base is None:
                log.warning("ARVEX_DESK_URL must be http:// to a loopback, LAN or keyed tailnet IPv4; desk is off")
            self.bridge = DeskBridge(base, key=key if len(key) >= 16 else "") if base is not None else None
        return True

    def tools(self) -> list[Tool]:
        return []  # free-form text must never move furniture

    def match(self, text: str) -> DeskAction | str | None:
        return desk_command(text)

    async def run(self, ctx: SkillContext, request: Any) -> str:
        if self.bridge is None:
            return NOT_SET
        if request == "unclear":
            return WHICH
        action: DeskAction = request
        if action.button == "stop":
            return await self._stop_from_run()
        if getattr(ctx.speaker, "trigger", "") == "remote":
            return AT_THE_PC  # nobody may be at the desk to see it move; phone desk control is a later ticket
        brain = getattr(ctx.assistant, "brain", None)
        policy = getattr(brain, "policy", None)
        if policy is None:
            return NO_GATE
        pause = getattr(brain, "pause", None)
        if pause is not None and pause.paused:
            return PAUSED
        preset = action.button.startswith("m")
        args = {"button": action.button, "ms": PRESET_MS if preset else action.ms}
        if preset and not policy.speaker_allows(Tier.CONFIRM, ctx.speaker):
            # A full preset travel needs a known voice (as a CONFIRM tool would), not a TV saying "standing desk".
            await policy.finish(self._tool, args, Verdict(False, Tier.SAFE), False, "voice lock: preset")
            return NOT_YOUR_VOICE
        verdict = await policy.check(self._tool, args, brain.confirm, speaker=ctx.speaker)
        if not verdict.allowed:
            return SWITCHED_OFF if not policy.is_enabled(self._tool.name) else LEFT_ALONE
        if show := room_show_of(getattr(ctx.assistant, "skills", None)):
            show.cancel_desk()  # this command takes over from a room show desk move (#1719)
        self._last_press = time.monotonic()  # before sending, so a stop said while it is sent still counts
        stops, paused_in_gap = self._stops, False

        def stopped() -> bool:  # a /stop or a pause in a preset's gap: no preset press
            nonlocal paused_in_gap
            paused_in_gap = pause is not None and pause.paused  # a pause that never called stop_now
            return self._stops != stops or paused_in_gap

        if preset:  # the keypad may be asleep: a wake press, then the preset press (#1945)
            ok = await press_preset(self.bridge.press, action.button, stopped, self._clock, self._sleep)
        else:
            ok = await self.bridge.press(action.button, action.ms)
        await asyncio.to_thread(save_last, "unknown")  # so the room show's next wake lowers it first
        if preset and self._stops != stops:  # the Stop button in the gap: no preset press, so not "unreachable"
            await policy.finish(self._tool, args, verdict, ok, "stopped before the preset press")
            return STOPPED
        if paused_in_gap:
            await policy.finish(self._tool, args, verdict, ok, "paused before the preset press")
            return PAUSED
        await policy.finish(self._tool, args, verdict, ok, "pressed" if ok else "bridge unreachable")
        return action.spoken if ok else UNREACHABLE

    async def press_preset(self, button: str, why: str) -> bool | None:
        """A preset (wake tap, then preset tap, #1945) for desk-on-wake (#1666), gated and logged as a spoken command,
        nobody to ask. True: the bridge took it, or a stop/pause came in the gap. False: it didn't. None: not sent."""
        brain = getattr(getattr(self._ctx, "assistant", None), "brain", None)
        policy, pause = getattr(brain, "policy", None), getattr(brain, "pause", None)
        if self.bridge is None or policy is None or button not in ("m1", "m2", "m3", "m4") or (pause and pause.paused):
            return None
        args = {"button": button, "ms": PRESET_MS}
        verdict = await policy.check(self._tool, args, brain.confirm)
        if not verdict.allowed:
            return None
        self._last_press, stops, gap = time.monotonic(), self._stops, False  # a plain "stop" soon after stops it too

        def stopped() -> bool:  # a /stop or a pause in the gap: no preset tap, no complaint, and the cooldown starts
            nonlocal gap
            return (gap := self._stops != stops or (pause is not None and pause.paused))

        ok = await press_preset(self.bridge.press, button, stopped, self._clock, self._sleep)
        result = "stopped before the preset press" if gap else "pressed" if ok else "bridge unreachable"
        await policy.finish(self._tool, args, verdict, ok, f"{why}: {result}")
        return ok or gap

    async def stop_now(self, text: str | None) -> str | None:
        """Stop the desk ahead of everything else, when `text` (None: the Stop button or kill switch) asks for it."""
        if self.bridge is None:
            return None
        kind = "plain" if text is None else desk_stop_words(text)
        if kind is None:
            return None
        if kind == "plain" and not self._in_window():
            return None  # a plain "stop" with no desk command just before: not for the desk
        return await self._stop()

    async def _stop_from_run(self) -> str:
        """A stop that reached `run()`. Usually `stop_now` already sent /stop on these words and was cut off by
        the assistant's timeout: then say so and never send it again (no retry). Otherwise (words that only
        `run()` saw, such as a heard-check correction) stop now."""
        cut_off, self._stop_cut_off = self._stop_cut_off, None
        if cut_off is not None and time.monotonic() - cut_off < STOP_WINDOW:
            await self._log_stop(False, "no answer in time")
            return UNREACHABLE
        return await self._stop()

    def _in_window(self) -> bool:
        return self._last_press is not None and time.monotonic() - self._last_press < STOP_WINDOW

    async def _stop(self) -> str:
        """Call /stop once (never gated: stopping is always allowed), log it, and say how it went."""
        self._last_press = None  # one stop per command: a later plain "stop" means what it always did
        self._stops += 1
        self._stop_cut_off = time.monotonic()  # stays set only if this call is cancelled before the bridge answers
        ok = await self.bridge.stop()
        self._stop_cut_off = None
        await self._log_stop(ok, "stopped" if ok else "bridge unreachable")
        return STOPPED if ok else UNREACHABLE

    async def _log_stop(self, ok: bool, result: str) -> None:
        brain = getattr(getattr(self._ctx, "assistant", None), "brain", None)
        policy = getattr(brain, "policy", None)
        if policy is not None:
            await policy.finish(self._tool, {"button": "stop", "ms": None}, Verdict(True, Tier.SAFE), ok, result)

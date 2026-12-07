"""Routed commands, the kill switch, wake and toast switches and memory answers (#1786, stage 4 of #1630).

Names that live on `arvex.assistant` (and that tests patch there, such as `route_words`) are read through
`_assistant()` at run time.
"""

from __future__ import annotations

import asyncio
import logging

from .. import lifeline
from ..commands import (
    ALREADY_ON_REPLY,
    RESUMED_REPLY,
    STOPPED_IDLE_REPLY,
    STOPPED_REPLY,
    TOASTS_ALREADY_OFF,
    TOASTS_ALREADY_ON,
    TOASTS_OFF,
    TOASTS_ON,
    WAKE_ALREADY_OFF,
    WAKE_ALREADY_ON,
    WAKE_NEVER_BUILT,
    WAKE_OFF,
    WAKE_ON,
    memory_command,
)
from ..heard import Checked
from ..intent import GuessedCommand, Resolved, Target, fill, learn_words, targets_for
from ..intent import current as router_setting
from ..memory import READ_IN_FULL, READ_LATEST, SAID_MEMORY_OFF, SAID_NOTHING_ON_FILE, spoken_list
from ..skills import SKILL_FAILED, find_skill
from ..tools.base import Tier
from ..voiceid import SpeakerCheck, SpeakerResult
from .helpers import _assistant

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class RoutingMixin:
    """`Assistant` methods that run routed commands and the fixed switches that answer in one line."""

    async def _route_command(self, text: str) -> Resolved | None:
        """The command the router (#926) found for loose wording, ready to run, or None for the brain."""
        setting = router_setting()
        if not setting.enabled:
            return None
        try:
            if self._router_targets is None:
                self._router_targets = targets_for(self.skills)
                learn_words(self._router_targets)
            tools = getattr(self.brain, "tools", None)
            targets = [t for t in self._router_targets if not t.tool or (tools is not None and tools.get(t.tool))]
            skipped = getattr(self.brain, "claude_skipped", None)
            routed = await _assistant().route_words(text, targets, setting, getattr(self.brain, "client", None),
                                                    getattr(self.brain, "spend_cap", None),
                                                    haiku_ok=not (skipped is not None and skipped()))
            self._turn_router_ms = routed.ms  # for the Turn timing line (#1962)
            return self._resolve_route(routed.target, routed.args) if routed.target is not None else None
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - the router only ever saves a turn; on any failure the brain answers
            log.warning("Command router failed (%s); the brain answers", type(exc).__name__)
            return None

    def _resolve_route(self, target: Target, args: dict) -> Resolved | None:
        """Check a routed command can really run: its own matcher takes the canonical wording, or its tool's
        arguments are complete. None sends the turn to the brain with the words as they were said."""
        if target.tool:
            return Resolved(target, {**target.tool_args, **args})
        phrase = fill(target.phrase, args)
        if phrase is None:
            return None
        if not target.skill:
            return Resolved(target, args, phrase) if target.check is not None and target.check(phrase) else None
        found = find_skill(self.skills, phrase)
        if found is None or found[0].name != target.skill:
            log.info("Command router: %s didn't take its own wording; the brain answers", target.name)
            return None
        return Resolved(target, args, phrase, self._skill_tier(*found))

    async def _run_routed(self, routed: Resolved, text: str, limits: Checked | None, speaker: SpeakerCheck | None):
        """Run a routed command the way its exact wording runs, with the same voice lock and confirm. A guessed
        command above SAFE that has no spoken question of its own is asked about first."""
        target = routed.target
        self._turn_what = target.name
        if target.tool:
            yield await self._run_routed_tool(routed, text, speaker)
            return
        if routed.tier is not Tier.SAFE:
            if held := await self._locked_line(routed.tier, speaker):
                yield held
                return
            if not await self._confirm_guess(target, routed.tier):
                yield _assistant().SAID_ROUTE_LEFT
                return
        async for piece in self._reply(routed.phrase, limits=limits, speaker=speaker, routed_from=text):
            yield piece

    async def _run_routed_tool(self, routed: Resolved, text: str, speaker: SpeakerCheck | None) -> str:
        """A routed tool through `brain.call_tool`: the same pause check, gate, confirm and action log as Claude's."""
        result = await speaker.result() if speaker is not None else None
        if result is None:  # voice lock is off: no check ran, as for a skill that needs the speaker
            result = SpeakerResult("unknown", self._turn_trigger, None, "voice_lock_off")
        said, ok = await self.brain.call_tool(routed.target.tool, routed.args, text, speaker=result)
        if ok:
            return said
        if said.startswith("Error: not allowed"):
            return self.brain.voice_lock_refusal() or _assistant().SAID_ROUTE_LEFT
        if said.startswith("Error: declined"):  # a no that asked for a change: nothing ran, and no guess is retried
            return _assistant().SAID_ROUTE_LEFT
        if said.startswith("Error: tools are paused"):
            return _assistant().SAID_ROUTE_PAUSED
        return SKILL_FAILED if said.startswith("Error:") else said

    async def _confirm_guess(self, target: Target, tier: Tier) -> bool:
        """A spoken yes before a guessed command above SAFE. Only a clear yes runs it; any failure is a no."""
        try:
            return await self.brain.confirm(GuessedCommand(target, tier), {}, tier)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - no answer means nothing runs
            log.warning("Asking about a guessed command failed (%s)", type(exc).__name__)
            return False

    async def _kill_switch(self, switch: str) -> str:
        """Run "stop" (pause tools, cancel jobs) or "resume" from the kill switch. Returns what to say."""
        if switch == "stop":
            log.info("Kill switch: cancelling jobs and pausing tools")
            await asyncio.to_thread(lifeline.mark_voice_stop, True)  # the starter won't reopen ARVEX now (G#416)
            return await self._stop_everything()
        await asyncio.to_thread(lifeline.mark_voice_stop, False)
        changed = self.pause.resume()
        await self.hub.set_paused(False)
        return RESUMED_REPLY if changed else ALREADY_ON_REPLY

    async def _stop_everything(self) -> str:
        """Pause tools, then cancel every job. Safe to repeat. Returns what to say."""
        self.pause.pause()  # first, so nothing new can start while jobs are being cancelled
        # Anything physical, such as a moving desk (#1664), stops alongside: a hung bridge never delays the jobs.
        urgent = asyncio.ensure_future(self._urgent_stop(None))
        try:
            await self.hub.set_paused(True)
            cancelled = await self.jobs.cancel_all() if self.jobs is not None else 0
        finally:
            await urgent  # never raises; at most URGENT_TIMEOUT
        return STOPPED_REPLY if cancelled else STOPPED_IDLE_REPLY

    def _set_wake(self, on: bool) -> str:
        """Turn the wake word on or off for this run and return what ARVEX says."""
        if self.wake is None:
            return WAKE_NEVER_BUILT if on else WAKE_ALREADY_OFF
        if on == self._wake_on:
            return WAKE_ALREADY_ON if on else WAKE_ALREADY_OFF
        self._wake_on = on
        return WAKE_ON if on else WAKE_OFF

    def _set_desktop_toasts(self, on: bool) -> str:
        """Turn Windows pop-ups for alerts on or off for this run and return what ARVEX says."""
        if on == self.desktop_toasts_on:
            return TOASTS_ALREADY_ON if on else TOASTS_ALREADY_OFF
        self.desktop_toasts_on = on
        return TOASTS_ON if on else TOASTS_OFF

    async def _memory_answer(self, text: str) -> str | None:
        """ARVEX's answer to a command about what it remembers, or None if `text` isn't one."""
        command = memory_command(text)
        if command is None:
            return None
        kind = command[0]
        if kind == "close" and self.hub.panel != "memory":
            return None  # "close that" is for something else
        memory = self.memory
        if memory is None:
            return SAID_MEMORY_OFF
        if kind == "list":
            total = await memory.count()
            return spoken_list(await memory.recent(READ_IN_FULL if total <= READ_IN_FULL else READ_LATEST), total)
        if kind == "forget_all":
            total = await memory.count()
            if total == 0:
                return SAID_NOTHING_ON_FILE
            memory.arm_forget_all()
            return (f"That will delete all {total} {'thing' if total == 1 else 'things'} I know about you. "
                    "Say 'yes, do it' to confirm.")
        return await self.control_memory_page(kind == "show")

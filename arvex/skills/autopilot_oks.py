"""The autopilot skill's final OKs: what waits, the answers, the reminders (#1745: moved out of autopilot.py)."""

from __future__ import annotations

import asyncio
import logging

from ..autopilot.jobs import PLATFORM_REF
from ..autopilot.oks import BY_HAND, OkItem, item_line, waiting_line
from . import Skill, SkillContext
from .autopilot_phrases import APPROVED_LINES, SAID_AT_THE_PC, SAID_NOT_STARTED, SAID_PLATFORM_APPROVED
from .autopilot_spoken import _yes_words

log = logging.getLogger("arvex.skills.autopilot")  # the old logger name, so log records read as before #1745


class AutopilotOksMixin:
    """answer_ok, _step_for, _offer, _save_oks and remind of AutopilotSkill (#1745)."""

    async def answer_ok(self, answer: str, ctx: SkillContext | None = None) -> str:
        """The final OKs (#976): read out what waits, or take Dilshan's answer to the item read out last. A yes
        to an item that a skill finishes itself (its `ok_ref` starts the item's ref) runs that skill's
        `ok_approved` now, and the item leaves the queue: the YouTube upload of the autopilot's Short."""
        oks = self.oks
        if answer == "list":
            if oks.waiting():
                oks.answered()  # he heard them: the 5-minute nudges stop until something new arrives
                await self._save_oks()
            return self._offer(oks.waiting(), waiting_line(oks.waiting()))
        offered = self._offered
        if answer == "loose":
            item = next((i for i in oks.waiting() if offered is not None and i.id == offered[0]), None)
            if item is None:
                self._offered = None
                return "That one isn't waiting any more."
            self._offered = (item.id, self.clock(), self._turn)  # the exact words still count right after this
            return f"To be safe I need the exact words: say {_yes_words(item)}. Or say not now, or drop it."
        self._offered = None
        if answer == "later":
            oks.snooze()
            await self._save_oks()
            return "OK, not now. It stays on the list, and I won't remind you until something new comes in."
        item = next((i for i in oks.waiting() if offered is not None and i.id == offered[0]), None)
        if item is None:
            return "That one isn't waiting any more."
        oks.answered()
        if answer == "drop":
            oks.drop(item.id)
            said = "Dropped."
        elif item.kind in BY_HAND:
            oks.drop(item.id)  # never run by ARVEX: it leaves the queue once Dilshan knows
            said = "That one's yours to do by hand, so I've taken it off the list."
        else:
            step = self._step_for(item.ref)
            if step is not None and getattr(getattr(ctx, "speaker", None), "trigger", "") == "remote":
                return SAID_AT_THE_PC  # the item keeps waiting for a yes at the PC
            if step is None:
                oks.approve(item.id)
                oks.done(item.ref)  # nothing finishes it later: it leaves now, never "expired" after 7 days
                said = (SAID_PLATFORM_APPROVED if item.ref.startswith(PLATFORM_REF)
                        else APPROVED_LINES.get(item.kind, "Approved."))
            else:
                try:
                    said, finished = await step.ok_approved(ctx or self._ctx, item.ref)
                except Exception as exc:
                    log.warning("Autopilot: %s couldn't finish an OK item (%s)", step.name, type(exc).__name__)
                    said, finished = SAID_NOT_STARTED, False
                if finished:  # only now does the item leave: a start that failed keeps it waiting
                    oks.approve(item.id)
                    oks.done(item.ref)  # finished by the skill, never again by a later job run
        await self._save_oks()
        return self._offer(oks.waiting(), said)

    def _step_for(self, ref: str) -> Skill | None:
        """The skill that finishes this item itself on a yes, or None (then a yes only approves it)."""
        for skill in getattr(self._ctx.assistant, "skills", None) or []:
            prefix = getattr(skill, "ok_ref", "")
            if prefix and ref.startswith(prefix) and callable(getattr(skill, "ok_approved", None)):
                return skill
        return None

    def _offer(self, items: list[OkItem], opening: str) -> str:
        if not items:
            self._offered = None
            return opening
        first = items[0]
        self._offered = (first.id, self.clock(), self._turn)
        lead = "First" if opening.endswith("waiting for your OK.") else "Next"
        return f"{opening} {lead}, {item_line(first)}. Say {_yes_words(first)}, not now, or drop it."

    async def _save_oks(self) -> None:
        try:
            await asyncio.to_thread(self.oks.save)
        except OSError as exc:
            log.warning("The OK queue could not be saved (%s)", type(exc).__name__)

    async def remind(self) -> None:
        """One reminder line when one is due: every 5 minutes until Dilshan answers, never in quiet hours,
        a meeting recording or a tools pause. Items still expire in a meeting or pause."""
        notifier = self._ctx.notifier
        quiet = getattr(notifier, "quiet_now", None)
        if callable(quiet) and quiet():
            return  # not held for later either: a pile of nudges at the end of quiet hours helps nobody
        expired = self.oks.expire()
        if expired:
            log.info("Autopilot: %d item(s) waiting for an OK expired.", len(expired))
        paused = getattr(getattr(self._ctx.assistant, "pause", None), "paused", False)
        line = None if paused or self._in_meeting() else self.oks.reminder()  # skipped, not saved up
        if expired or line is not None:
            await self._save_oks()
        if line is not None:
            await self._notify(line, budget="oks")

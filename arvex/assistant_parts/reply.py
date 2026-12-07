"""`Assistant._reply`: Claude's reply, or ARVEX's own answer to a command it handles itself (#1855, stage 7 of
#1630). It holds nothing else; the commands ARVEX answers itself live in `own_commands.py` (#1870).
"""

from __future__ import annotations

import logging

from ..commands import jobs_command
from ..heard import Checked
from ..jobs import spoken_summary
from ..memory import SAID_WIPE_CANCELLED, SAID_WIPED, is_wipe_confirm
from ..skills import find_skill, run_skill
from ..tools.base import Tier
from ..voiceid import SpeakerCheck, SpeakerResult

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class ReplyMixin:
    """`Assistant._reply` and nothing else."""

    async def _reply(self, text: str, line: str | None = None, limits: Checked | None = None,
                     speaker: SpeakerCheck | None = None, guest: bool = False, routed_from: str | None = None):
        """Claude's reply as it streams, or ARVEX's own answer to a command it handles itself.

        `speaker` is this turn's voice lock check. Commands that act, reveal or unpair are held for
        Dilshan's voice here and in `_own_command` (`own_commands.py`, which holds most of them); the stop
        commands and harmless face and screen commands never are.
        `guest`: a guest voice (#132), so none of the owner's commands, skills or memory apply.
        `routed_from` (#926): `text` is a command's own wording the router picked for these words, so the
        turn hooks and the router don't run again, and the brain gets these words if nothing takes `text`.
        """
        for skill in self.skills if routed_from is None else ():
            try:
                skill.on_turn()
            except Exception as exc:  # noqa: BLE001 - one skill's hook never stops a turn
                log.warning("Skill %s failed at the start of a turn (%s)", skill.name, type(exc).__name__)
        if line is not None:
            yield line
            return
        if guest:
            async for piece in self._guest_reply(text, limits, speaker):
                yield piece
            return
        if limits is not None and limits.safe_only:
            # Unsure what was heard (#680): no local command or skill, only Claude, with SAFE tools alone.
            yield limits.prefix + " "
            extra = {} if speaker is None else {"speaker": speaker}  # as below: unchanged without voice lock
            if self._turn_brief:
                extra["brief"] = True
            async for delta in self.brain.reply(text, safe_only=True, **extra):
                yield delta
            await self._send_sources()
            return
        if self.memory is not None and self.memory.take_forget_all():
            # Checked on the owner's own words, never on anything Claude passed to a tool.
            if is_wipe_confirm(text) and (held := await self._locked_line(Tier.CONFIRM, speaker)):
                yield held
                return
            if is_wipe_confirm(text):
                log.info("Forgot all memories (%d)", await self.memory.delete_all())
                yield SAID_WIPED
                return
            yield SAID_WIPE_CANCELLED + " "
            if len(text.split()) <= 4:  # a short answer is just an answer; a longer one may be a real request
                return
        take_notice = getattr(self.synthesizer, "take_notice", None)
        notice = take_notice() if take_notice is not None else None
        if notice:  # e.g. the cloned voice isn't set up: said once, before the first reply
            yield notice + " "
        if (said := await self._own_command(text, speaker)) is not None:
            yield said
            return
        found = find_skill(self.skills, text)
        if found is not None:
            skill, request = found
            if (held := await self._locked_line(self._skill_tier(skill, request), speaker)):
                yield held
                return
            log.info("Skill %s", skill.name)
            self._turn_what = skill.name
            if getattr(skill, "needs_speaker", False):  # for this run only: a later turn never sees this turn's verdict
                result = await speaker.result() if speaker is not None else None
                if result is None:  # voice lock is off: no check ran, but the skill still needs to know a phone asked
                    result = SpeakerResult("unknown", self._turn_trigger, None, "voice_lock_off")
                self.skill_context.speaker = result
            try:
                async for piece in run_skill(skill, self.skill_context, request):
                    yield piece
            finally:
                self.skill_context.speaker = None
            return
        job_request = jobs_command(text) if self.jobs is not None else None
        if job_request is not None and job_request[0] == "cancel" and not self.jobs.is_cancel_request(job_request[1]):
            job_request = None  # "cancel my meeting" is for Claude, not a job
        if job_request is not None:
            kind, target = job_request
            if kind == "status":
                yield spoken_summary(self.jobs.list())
            elif held := await self._locked_line(Tier.CONFIRM, speaker):
                yield held
            else:
                yield await self.jobs.cancel_by_name(target)
            return
        if routed_from is not None:
            text = routed_from  # nothing took the command's own wording after all: the brain gets what was said
        elif (routed := await self._route_command(text)) is not None:
            async for piece in self._run_routed(routed, text, limits, speaker):
                yield piece
            return
        # Without voice lock the call is exactly what it was; with it, the brain gets this turn's check.
        extra: dict = {} if speaker is None else {"speaker": speaker}
        if self._turn_brief:
            extra["brief"] = True
        replies = self.brain.reply(text, **extra)
        async for delta in replies:
            yield delta
        await self._send_sources()

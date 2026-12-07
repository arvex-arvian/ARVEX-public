"""The heard check (#680): act on what was heard, or first check it with the user (#1855, stage 7 of #1630)."""

from __future__ import annotations

import logging

from ..commands import is_stop_command, notes_command, stop_command
from ..heard import (
    ASK_AGAIN,
    CANCELLED,
    I_HEARD,
    LEFT_ALONE,
    MAX_PROMPTS,
    NOT_CAUGHT,
    READBACK,
    SAY_AGAIN,
    Checked,
    Verdict,
    clear_yes,
    judge,
    looks_like_question,
    read_answer,
    said_instead,
    spoken,
)
from ..skills import find_session, find_skill
from ..voiceid import SpeakerCheck
from .types import Event

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class HeardCheckMixin:
    """`Assistant._check_heard`: the "did you mean ...?" read-back before a turn runs."""

    async def _check_heard(self, text: str, confidence: float | None) -> Checked | Event | None:
        """Act on `text`, or first check with the user when speech to text wasn't sure of it (#680).

        Returns what may go on to run (with any limits), None to drop the turn, or the event that cut in.
        Logs only the confidence and the decision, never the words.
        """
        self._corrected_from = None
        if is_stop_command(text) or stop_command(text) == "stop":
            return Checked(text)  # stopping on a mishear is harmless
        prompts = 0
        asked_again = False  # "say it again?" is asked at most once per turn, so noise never loops (#916)
        corrected_by: SpeakerCheck | None = None  # once "no, I said ..." replaces the words, its voice counts
        while True:
            verdict = judge(text, confidence, self.heard_check)
            if verdict is Verdict.ACT:
                return Checked(text, speaker=corrected_by)
            if verdict is Verdict.UNCLEAR:
                # Only with someone at the mic: never for an /api/ask or phone turn (#916).
                if asked_again or prompts >= MAX_PROMPTS or self._turn_id or self._turn_trigger == "remote" \
                        or not (self.follow_up_seconds > 0 and self.can_listen):
                    log.info("Heard check: confidence %.2f, noise, not read back", confidence)
                    return await self._drop(NOT_CAUGHT)
                asked_again, prompts = True, prompts + 1
                log.info("Heard check: confidence %.2f, noise, asked to say it again", confidence)
                interrupted = await self._say(SAY_AGAIN)
                if interrupted is not None:
                    return interrupted
                text = await self._listen(self.follow_up_seconds, follow_up=True)
                confidence = self._heard_confidence
                if not text or is_stop_command(text) or stop_command(text) == "stop":
                    log.info("Heard check: nothing said again")
                    return None  # silence, "stop" or the hotkey: idle with no extra line
                corrected_by = self._take_check() or self._text_check("wake")  # the new words' own voice
                continue
            if verdict is Verdict.QUESTION and not looks_like_question(text) and (
                    find_skill(self.skills, text) or notes_command(text) is not None
                    or find_session(self.skills, self.skill_context, text) is not None):
                verdict = Verdict.ASK  # plain words, but a command, notes or a session would run: read back first
            if verdict is Verdict.QUESTION:
                log.info("Heard check: confidence %.2f, answered with what was heard", confidence)
                return Checked(text, safe_only=True, prefix=I_HEARD.format(text=spoken(text)), speaker=corrected_by)
            if prompts >= MAX_PROMPTS:
                log.info("Heard check: confidence %.2f, no", confidence)
                return await self._drop(LEFT_ALONE)
            prompts += 1
            log.info("Heard check: confidence %.2f, asked", confidence)
            interrupted = await self._say(READBACK.format(text=spoken(text)))
            if interrupted is not None:
                return interrupted
            while True:  # until the answer is clear, or the prompts run out
                answer = await self._listen(self.follow_up_seconds, follow_up=True)
                answer_confidence = self._heard_confidence
                if not answer or is_stop_command(answer):
                    log.info("Heard check: no")
                    return await self._drop(LEFT_ALONE if not answer else CANCELLED)
                kind, rest = read_answer(answer)
                if kind == "no":
                    log.info("Heard check: no")
                    return await self._drop(CANCELLED)
                if kind == "yes":
                    if clear_yes(answer_confidence, self.heard_check):
                        log.info("Heard check: yes")
                        return Checked(text, speaker=corrected_by)
                    if prompts >= MAX_PROMPTS:
                        log.info("Heard check: unclear, no")
                        return await self._drop(LEFT_ALONE)
                    prompts += 1
                    log.info("Heard check: unclear, asked again")
                    interrupted = await self._say(ASK_AGAIN)
                    if interrupted is not None:
                        return interrupted
                    continue
                log.info("Heard check: corrected")
                if said_instead(answer) is not None:  # not just an unrelated new request
                    self._corrected_from = text  # logged by _handle once the corrected sentence is going to run
                text, confidence = rest, answer_confidence
                corrected_by = self._take_check() or self._text_check("wake")  # no check: unknown, never the first one
                break

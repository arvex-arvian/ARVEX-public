"""Spoken confirmation before a risky tool runs (#48).

`SpokenConfirmer` is the `Confirmer` the brain hands to the tool policy. It speaks one sentence
naming the exact action, listens for up to 10 s for the answer, and returns True only for a
clear yes. A spoken answer to a CONFIRM question that is neither yes nor no gets one "Sorry, was that a yes?"
(#1963); everything else cancels and nothing is retried. The mic opens only after the question
has been spoken, and the answer never reaches Claude, with one exception: for an `editable` tool a
declined "no, change it to ..." is kept in `edit` and passed on as data, so a new version can be read
back. It never approves anything; each version needs its own fresh yes.

CONFIRM tier: a spoken yes, or a tap (hotkey or click on the face). STRONG tier: only the full
phrase "yes, do it"; a tap or a bare yes does not confirm. Escape or a spoken no cancels either.
CONFIRM tier also takes PHONE: a Face ID approval the phone server has already checked (#14). It is ignored for
STRONG and while voice lock is on.
The assistant supplies the ears and the voice through the small `ConfirmIO` protocol, so tests
need no microphone or speakers.

Voice lock (#131): while it is on, a spoken yes approves only when the answer's own audio is Dilshan's voice
(`match`). A clear other voice cancels at once. A yes too short or unclear to check gets one request for a longer
answer, and a second answer that isn't a match cancels and points to the hotkey: it fails closed. A spoken no, a
tap, Escape and silence work as before. The audio is scored in memory and never kept.
"""

from __future__ import annotations

import logging
import secrets
import time
from collections.abc import Callable

# The answer kinds, spoken lines and action sentence live in confirm_lines.py, the confirmer's state and small
# helpers in confirm_base.py (#1732); imported back so `from arvex.confirm import ...` keeps working.
from .confirm_base import ConfirmerBase
from .confirm_lines import (  # noqa: F401
    _EDIT_START,
    ANSWER_SECONDS,
    ASK_CONFIRM,
    ASK_FALLBACK,
    ASK_STRONG,
    ASK_STRONG_REVERSIBLE,
    BUSY,
    CANCELLED_NO,
    CANCELLED_SILENCE,
    CANCELLED_STRONG,
    CANCELLED_UNCLEAR,
    CANCELLED_UNCLEAR_AGAIN,
    ERROR,
    ESCAPE,
    FAILED,
    MAX_ACTION_WORDS,
    MAX_EDIT_CHARS,
    NOT_YOUR_VOICE,
    PHONE,
    PLAYED,
    REASK,
    SAY_MORE,
    SAY_MORE_STRONG,
    SILENCE,
    SPEECH,
    STILL_NOT_SURE,
    TAP,
    TAP_NOT_ENOUGH,
    TYPED,
    ConfirmEvent,
    ConfirmIO,
    Heard,
    LockRefused,
    describe_action,
    pick,
)
from .memory import is_confirm_no, is_confirm_yes, is_wipe_confirm
from .tools.base import Tier, Tool

log = logging.getLogger(__name__)


class SpokenConfirmer(ConfirmerBase):
    def __init__(self, io: ConfirmIO, clock: Callable[[], float] = time.monotonic,
                 timeout: float = ANSWER_SECONDS, on_event: ConfirmEvent | None = None,
                 lock_on: Callable[[], bool] = lambda: False, on_lock_refused: LockRefused | None = None) -> None:
        self.io = io
        self._lock_on = lock_on  # voice lock is on now (actions or all): a spoken yes must be Dilshan's voice
        self._on_lock_refused = on_lock_refused
        self._on_event = on_event
        self._current_id: str | None = None
        self._current_tier: Tier | None = None
        self._timed_out = False
        self._clock = clock
        self._timeout = timeout
        self._pending = False
        self._last_line: str | None = None
        self._last_result: str | None = None  # approved, timeout, cancelled or busy
        # For an `editable` tool only: the words of a "no, change it to ..." answer from the last call.
        # It is passed on as data. It can never approve anything.
        self.edit: str | None = None

    async def __call__(self, tool: Tool, args: dict, tier: Tier, *, prefix: str = "") -> bool:
        if self._pending:
            self._last_result = "busy"
            await self.io.say(BUSY)
            return False
        self.edit = None
        self._pending = True
        self._timed_out = False
        approved = False
        question_id = secrets.token_hex(8)
        self._current_id = question_id
        self._current_tier = tier
        try:
            line = describe_action(tool, args, tier, prefix)
            self._emit({"type": "confirm", "id": question_id, "action": line, "tier": tier.value,
                        "seconds": ANSWER_SECONDS})
            approved = await self._confirm(tool, line, tier)
            return approved
        finally:
            self._pending = False
            self._current_id = None
            self._current_tier = None
            result = "approved" if approved else "timeout" if self._timed_out else "cancelled"
            self._last_result = result
            self._emit({"type": "confirm_done", "id": question_id, "result": result})

    async def _confirm(self, tool: Tool, line: str, tier: Tier) -> bool:
        asked = await self.io.ask(line)
        if asked.kind == FAILED:
            self._timed_out = True
            # They could not hear the action, so a yes would be uninformed: no mic, no run.
            log.warning("Confirmation for %s cancelled: the question could not be spoken.", tool.name)
            await self._cancel(CANCELLED_SILENCE)
            return False
        deadline = self._clock() + self._timeout
        heard = None if asked.kind == PLAYED else asked  # a tap, Escape or typed text cut the question short
        asked_again = False  # the one request for a longer yes (#131)
        reasked = False  # the one "Sorry, was that a yes?" (#1963), apart from the voice lock's request
        while True:
            if heard is None:
                remaining = deadline - self._clock()
                heard = await self.io.hear(remaining) if remaining > 0 else Heard(SILENCE)
            kind, text, speaker = heard.kind, heard.text, heard.speaker
            heard = None
            if kind == ESCAPE:
                log.info("Confirmation for %s cancelled with Escape.", tool.name)
                return False
            if kind == TAP:
                if tier is not Tier.STRONG:
                    return True
                await self.io.say(TAP_NOT_ENOUGH)  # the action stays pending until the timeout
                continue
            if kind == PHONE:
                if tier is Tier.CONFIRM and not self._lock_on():
                    log.info("Confirmation for %s approved from the phone.", tool.name)
                    return True
                continue  # never enough for STRONG or under voice lock: the question stays open
            if kind == SILENCE:
                self._timed_out = True
            if kind in (SILENCE, ERROR):
                await self._cancel(CANCELLED_SILENCE)
            elif kind == SPEECH and ((tier is not Tier.STRONG and is_confirm_yes(text))
                                     or (tier is Tier.STRONG and is_wipe_confirm(text))):
                verdict = await self._voice_verdict(heard_speaker := speaker)
                if verdict == "match":
                    return True
                if verdict == "unsure" and not asked_again:
                    asked_again = True
                    await self.io.say(SAY_MORE_STRONG if tier is Tier.STRONG else SAY_MORE)
                    deadline = self._clock() + self._timeout
                    continue
                await self.io.say(NOT_YOUR_VOICE if verdict == "no_match" else STILL_NOT_SURE)
                log.info("Confirmation for %s refused by voice lock (%s).", tool.name, verdict)
                await self._lock_refused(tool, heard_speaker)
                return False
            elif kind == SPEECH and is_confirm_no(text):
                await self._cancel(CANCELLED_NO)
            elif kind == SPEECH and tier is Tier.STRONG and is_confirm_yes(text):
                await self._cancel(CANCELLED_STRONG)
            elif kind == SPEECH and getattr(tool, "editable", False) and _EDIT_START.match(text.strip()):
                # "No, make it say twenty minutes": nothing is sent, and no cancel line (a new read-back follows).
                self.edit = " ".join(text.split())[:MAX_EDIT_CHARS]
                log.info("Confirmation for %s declined with a change.", tool.name)
                return False
            elif kind == SPEECH and tier is Tier.CONFIRM and not reasked:
                # Unclear speech: ask once more. The same id comes again, so the card stays up and its clock restarts.
                reasked = True
                self._emit({"type": "confirm", "id": self._current_id, "action": line, "tier": tier.value,
                            "seconds": ANSWER_SECONDS})
                await self.io.say(REASK)
                deadline = self._clock() + self._timeout
                continue
            else:  # unclear twice, unclear to a STRONG question, or typed text: a UI message can never confirm
                await self._cancel(CANCELLED_UNCLEAR_AGAIN if reasked else CANCELLED_UNCLEAR)
            log.info("Confirmation for %s cancelled (%s).", tool.name, kind)
            return False

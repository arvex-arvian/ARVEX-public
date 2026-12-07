"""Voice lock and guest turns: whose voice a turn is, and what that voice may do (#1854, stage 6 of #1630).

`GUEST_WAIT_SECONDS` is read from `arvex.assistant` through `_assistant()` at run time, so a test that patches it
there still reaches this code.
"""

from __future__ import annotations

import logging
import time

import numpy as np

from ..brain import voice_lock_line
from ..guest import is_guest
from ..skills import Skill
from ..tools.base import Tier
from ..voiceid import SpeakerCheck, SpeakerResult
from ..voiceroles import FAMILY, FAMILY_LINE, GUEST, tools_for
from .helpers import _assistant
from .types import Event

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class SpeakerLockMixin:
    """`Assistant` methods that check a turn's voice against the voice lock and the guest policy."""

    # --- voice lock (#130) ------------------------------------------------
    def _lock_mode(self) -> str:
        policy = getattr(self.brain, "policy", None)
        return getattr(policy, "voice_lock", "off")

    def _start_check(self, audio: np.ndarray | None, trigger: str) -> SpeakerCheck | None:
        """Score this turn's audio now, alongside speech to text. None while the lock is off: nothing runs."""
        if self.voice_lock is None or self._lock_mode() == "off":
            return None
        return self.voice_lock.start(audio, trigger)

    def _text_check(self, trigger: str) -> SpeakerCheck | None:
        """The check for a turn that came as text: no audio, so unknown (unless it is ARVEX's own button)."""
        if self._lock_mode() == "off":
            return None
        return SpeakerCheck.done(SpeakerResult("unknown", trigger or "typed", None, "no_audio"))

    def _event_check(self, event: Event) -> SpeakerCheck | None:
        if self._lock_mode() == "off":
            return None
        if event.kind == "wake":  # a command said with the wake word: checked on that segment, or unknown
            return event.speaker or self._text_check("wake")
        return self._text_check(event.trigger)

    @staticmethod
    def _skill_tier(skill: Skill, request) -> Tier:
        try:
            return skill.tier_for(request) if hasattr(skill, "tier_for") else Tier.SAFE
        except Exception:
            log.exception("Skill %s failed to say how risky a request is; treating it as confirm", skill.name)
            return Tier.CONFIRM

    async def _log_lock_refused_yes(self, tool, result: SpeakerResult | None) -> None:
        """A spoken yes that voice lock didn't accept (#131): the verdict and score only, never audio or words."""
        if self.actions is None:
            return
        await self.actions.record(source="voice_lock", tool=getattr(tool, "name", "?"), args={},
                                  tier=Tier.CONFIRM.value, decision="blocked", confirmed=False, how="voice",
                                  ok=False, result="refused by voice lock", trusted=True,
                                  speaker=result.verdict if result is not None else "unknown",
                                  speaker_score=result.score if result is not None else None)

    async def _locked_line(self, tier: Tier, speaker: SpeakerCheck | None) -> str | None:
        """What to say instead if voice lock holds a command of this tier back for this voice, else None."""
        policy = getattr(self.brain, "policy", None)
        if policy is None or policy.voice_lock == "off":
            return None
        result = await speaker.result() if speaker is not None else None
        if policy.speaker_allows(tier, result):
            return None
        log.info("Voice lock held back a command (%s)", result.verdict if result is not None else "unknown")
        return voice_lock_line(policy, result, getattr(self.brain, "user_name", "Dilshan"))

    async def _guest_turn(self, speaker: SpeakerCheck | None) -> bool:
        """True if this turn's voice is a guest's (#132). A slow or missing check is the owner path, never a guest."""
        policy = getattr(self.brain, "policy", None)
        if speaker is None or policy is None or not policy.guest_mode or policy.voice_lock == "off":
            return False
        started = time.monotonic()
        # A later tool call waits on the same check again.
        result = await speaker.result(_assistant().GUEST_WAIT_SECONDS)
        guest = is_guest(policy, result)
        # A family member gets a few more tools on the same no-personal-context path (#254, arvex.voiceroles).
        family = guest and getattr(result, "role", None) == FAMILY
        if hasattr(self.brain, "guest_tools"):
            self.brain.guest_tools = tools_for(FAMILY if family else GUEST)
            self.brain.guest_line = FAMILY_LINE if family else ""
        log.debug("Guest decision: %s in %.0f ms", "family" if family else "guest" if guest else "owner",
                  (time.monotonic() - started) * 1000)
        if guest:
            self.guest_heard_at = time.time()  # wall clock, so the TV board's clock can be faked in tests (#84)
            if self.on_guest is not None:
                try:
                    self.on_guest()
                except Exception:  # a broken listener never breaks a turn
                    log.warning("A guest listener failed", exc_info=True)
        return guest

    async def _log_guest_turn(self, speaker: SpeakerCheck) -> None:
        """One action log line per guest turn: the verdict and score only, never audio or words."""
        if self.actions is None:
            return
        result = await speaker.result(_assistant().GUEST_WAIT_SECONDS)
        await self.actions.record(source="guest", tool="guest_turn", args={}, tier=Tier.SAFE.value,
                                  decision="allowed", confirmed=None, how="n/a", ok=True, result="guest turn",
                                  trusted=True, speaker=result.verdict, speaker_score=result.score)

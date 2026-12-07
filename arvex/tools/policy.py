"""One place decides whether a tool may run: tiers, the enabled list and permissions.toml.

Tiers: SAFE runs at once, CONFIRM needs a yes, BLOCKED never runs. STRONG is confirm that
needs the full spoken phrase; the confirmer is told the tier. The real confirmer is
`SpokenConfirmer` (arvex/confirm.py); `deny_all` stays the default where no one can be asked.

permissions.toml can only raise a tool's tier, never lower it, and a bad file never loosens
anything. Log lines carry the tool name and the reason, never the arguments.

Split (#1764): `parse_enabled` and `load_overrides` (the enabled list and permissions.toml) live in
`policy_overrides.py` and are re-exported here, so `policy.<name>` keeps working.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from ..actionlog import ActionLog
from .base import Tier, Tool, bump
from .policy_overrides import load_overrides, parse_enabled

__all__ = ["CLAUDE_BRAIN", "KEYBOARD_TRIGGERS", "LOCK_RANK", "VOICE_LOCK_MODES", "Confirmer", "Decision", "Tier",
           "ToolPolicy", "Verdict", "deny_all", "load_overrides", "parse_enabled"]

if TYPE_CHECKING:
    from ..voiceid import SpeakerResult

log = logging.getLogger(__name__)

CLAUDE_BRAIN = "claude"  # arvex.providers.CLAUDE: the brain that proposed a call; any other gets one extra step
_ORDER = {Tier.SAFE: 0, Tier.CONFIRM: 1, Tier.STRONG: 2, Tier.BLOCKED: 3}

# Asked for a yes on CONFIRM and STRONG tools: (tool, args, effective tier) -> allowed.
Confirmer = Callable[[Tool, dict, Tier], Awaitable[bool]]


async def deny_all(tool: Tool, args: dict, tier: Tier) -> bool:
    """The default confirmer where no one can be asked (self-check, tests): always no."""
    return False


class Decision(Enum):
    ALLOW = "allow"
    CONFIRM = "needs confirmation"
    DENY = "deny"


@dataclass
class Verdict:
    """What the gate decided for one call, kept so the outcome can be logged once the tool has run."""

    allowed: bool
    tier: Tier
    confirmed: bool | None = None  # None: nobody was asked
    how: str = "n/a"  # voice, button, timeout or n/a
    speaker: str = "n/a"  # voice lock verdict (match, no_match, unknown), or n/a while the lock is off
    speaker_score: float | None = None  # kept for the action log only
    voice_locked: bool = False  # refused by voice lock, before any question was asked
    answer: str | None = None  # an editable tool's declined call: what the owner said instead (#87)


VOICE_LOCK_MODES = ("off", "actions", "all")
LOCK_RANK = {mode: i for i, mode in enumerate(VOICE_LOCK_MODES)}
# Turns that start at this PC's keyboard (hotkey, click, typed text) are trusted for actions in "actions" mode.
KEYBOARD_TRIGGERS = ("hotkey", "typed")


class ToolPolicy:
    def __init__(self, enabled: frozenset[str] | None = None, overrides: dict[str, Tier] | None = None,
                 actions: ActionLog | None = None, voice_lock: str = "off", guest_mode: bool = True) -> None:
        self.enabled = enabled
        self.overrides = overrides or {}
        self.actions = actions
        self.voice_lock = voice_lock if voice_lock in LOCK_RANK else "actions"  # changed by voice until restart
        self.guest_mode = guest_mode  # #132: a no_match voice gets the guest helper; changed by voice until restart
        self.cant_check_told = False  # "voice lock can't check voices" is said once per run

    def speaker_allows(self, tier: Tier, speaker: SpeakerResult | None) -> bool:
        """The voice lock rule, in one place. No result at all counts as an unknown voice."""
        if self.voice_lock == "off":
            return True
        if speaker is not None:
            if speaker.trigger == "internal" or speaker.verdict == "match":
                return True
            if self.voice_lock == "actions" and speaker.trigger in KEYBOARD_TRIGGERS:
                return True
        return self.voice_lock == "actions" and tier is Tier.SAFE

    def is_enabled(self, name: str) -> bool:
        return self.enabled is None or name in self.enabled

    def tier_of(self, tool: Tool, tainted: bool = False, args: dict | None = None,
                proposer: str = CLAUDE_BRAIN) -> Tier:
        """The built-in tier, raised (never lowered) by permissions.toml.

        `args` lets a tool choose its tier per call (tool.tier_for). After outside text was read this
        turn (tainted) the result is bumped one tier stricter. A call proposed by a brain other than Claude
        (a local or free model, #172) goes through this same gate, and anything above SAFE is bumped one more
        tier: small models make more tool mistakes, so a risky call needs one extra confirmation.
        """
        tier_for = getattr(tool, "tier_for", None)  # a duck-typed test tool may not be a Tool subclass
        tier = tier_for(args) if args is not None and tier_for is not None else tool.tier
        override = self.overrides.get(tool.name)
        if override is not None:
            if _ORDER[override] < _ORDER[tier]:
                log.warning("permissions.toml tried to lower %s from %s; ignored.", tool.name, tier.value)
            else:
                tier = override
        if proposer != CLAUDE_BRAIN and tier not in (Tier.SAFE, Tier.BLOCKED):
            tier = bump(tier)
        return bump(tier) if tainted else tier

    def decide(self, tool: Tool, tainted: bool = False, args: dict | None = None,
               proposer: str = CLAUDE_BRAIN) -> tuple[Decision, str]:
        if not self.is_enabled(tool.name):
            return Decision.DENY, "tool is switched off"
        tier = self.tier_of(tool, tainted, args, proposer)
        if tier is Tier.BLOCKED:
            return Decision.DENY, "tool is blocked"
        if tier is Tier.SAFE:
            return Decision.ALLOW, "safe"
        return Decision.CONFIRM, f"{tier.value} tier"

    async def authorize(self, tool: Tool, args: dict, confirm: Confirmer = deny_all,
                        tainted: bool = False, source: str = "voice",
                        speaker: SpeakerResult | None = None) -> bool:
        return (await self.check(tool, args, confirm, tainted, source, speaker)).allowed

    async def check(self, tool: Tool, args: dict, confirm: Confirmer = deny_all,
                    tainted: bool = False, source: str = "voice", safe_only: bool = False,
                    speaker: SpeakerResult | None = None, proposer: str = CLAUDE_BRAIN) -> Verdict:
        """Decide one call. A refused call is logged here; an allowed one by finish() after it ran.

        Order: the tier (with the taint bump), switched off, blocked, voice lock, safe, then the question.
        A voice that fails the lock is refused before any confirm prompt is spoken.

        `safe_only` is for a turn whose words speech to text wasn't sure of (#680): anything above SAFE
        is refused without asking, so a misheard sentence can't be confirmed into an action.
        """
        tier = self.tier_of(tool, tainted, args, proposer)
        decision, reason = self.decide(tool, tainted, args, proposer)
        who: tuple[str, float | None] = ("n/a", None)
        if self.voice_lock != "off":
            who = (speaker.verdict, speaker.score) if speaker is not None else ("unknown", None)
        if decision is not Decision.DENY and not self.speaker_allows(tier, speaker):
            verdict = Verdict(False, tier, None, "n/a", who[0], who[1], True)
            log.warning("Refused tool %s: voice lock (%s, %s)", tool.name, who[0],
                        speaker.reason if speaker is not None else "no_audio")
            await self.finish(tool, args, verdict, False, "voice lock", source)
            return verdict
        if decision is Decision.ALLOW:
            return Verdict(True, tier, speaker=who[0], speaker_score=who[1])
        verdict = Verdict(False, tier, speaker=who[0], speaker_score=who[1])
        if safe_only and decision is Decision.CONFIRM:
            decision, reason = Decision.DENY, "unsure what was heard"
        if decision is Decision.CONFIRM:
            try:
                if await confirm(tool, args, tier):
                    return Verdict(True, tier, True, "voice", who[0], who[1])
            except Exception:
                log.exception("Confirmation for %s failed", tool.name)
            verdict.confirmed = False
            reason = f"{reason}, not confirmed"
            if getattr(tool, "editable", False):
                verdict.answer = getattr(confirm, "edit", None)
        log.warning("Refused tool %s: %s", tool.name, reason)
        await self.finish(tool, args, verdict, False, reason, source)
        return verdict

    async def finish(self, tool: Tool, args: dict, verdict: Verdict, ok: bool, result: str,
                     source: str = "voice") -> None:
        """Write the action log line for a call. Never raises."""
        if self.actions is None:
            return
        if verdict.allowed:
            kind = "allowed"
        else:
            kind = "blocked" if verdict.confirmed is None else "declined"
        extra = {}
        if verdict.speaker != "n/a":  # voice lock was on: the verdict and the score, never audio or a voiceprint
            extra = {"speaker": verdict.speaker, "speaker_score": verdict.speaker_score}
        await self.actions.record(source=source, tool=tool.name, args=args, tier=verdict.tier.value,
                                  decision=kind, confirmed=verdict.confirmed, how=verdict.how, ok=ok,
                                  result=result, trusted=not verdict.allowed or not tool.untrusted, **extra)

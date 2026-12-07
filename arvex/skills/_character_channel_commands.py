"""The character channel's setup and spoken commands: a mixin for `CharacterChannelSkill` (split out of
`character_channel.py`, #1746)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from ..autopilot.jobs import CHARACTER_SCHEDULE, character_per_week
from ..autopilot.routine import ALREADY_RUNNING, STARTED
from ..config import PROJECT_ROOT
from ..tools import Tier
from ..youtube import character as ch
from ..youtube.voiceover import DEFAULT_VOICE
from . import SkillContext, env_bool, env_str
from ._character_channel_state import ChannelState, _plain, load_state
from ._character_channel_text import (
    _MAKE,
    _NUMBERS,
    _OFF,
    _ON,
    _STATUS,
    _VOICE_IS,
    _VOICE_NEXT,
    _VOICE_TO,
    KEY,
    POSES,
    ROOT,
    SAID_CANT_START,
    SAID_FINISHING,
    SAID_IS_OFF,
    SAID_MAKING,
    SAID_NEW_BATCH,
    SAID_NO_NUMBERS,
    SAID_OFF,
    SAID_ON,
    SAID_ON_NO_AUTO,
    SAID_RUNNING,
    SAID_STATUS_NO_AUTO,
    SAID_STATUS_OFF,
    SAID_STATUS_ON,
    SAID_VOICE_IS,
    STATE,
)
from .autopilot import spoken_when

log = logging.getLogger(f"{__package__}.character_channel")  # the same logger as before the split


class _CommandsMixin:
    def setup(self, ctx: SkillContext) -> bool:
        try:
            self.profile = ch.load_profile(self.profile_path)
        except (OSError, ValueError) as exc:
            log.warning("The character profile could not be read (%s); the character channel is off.",
                        type(exc).__name__)
            return False
        self._ctx = ctx
        self.on = env_bool("ARVEX_CHARACTER_CHANNEL", False)
        self.per_week = character_per_week(env_str("ARVEX_CHARACTER_VIDEOS_PER_WEEK", ""))
        if self.poses is None:
            raw = Path(env_str("ARVEX_CHARACTER_POSES", "").strip() or POSES)
            self.poses = raw if raw.is_absolute() else PROJECT_ROOT / raw
        self.root = (self.root or ROOT) / self.profile.slug
        settings = ctx.settings
        self.owner = str(getattr(settings, "user_name", "") or "Dilshan")
        self.arvex_voices = {v.strip().lower() for v in (DEFAULT_VOICE, str(getattr(settings, "voice", "") or ""),
                                                          env_str("ARVEX_YOUTUBE_VOICE", "")) if v.strip()}
        self.state = load_state(self.root / STATE, self.profile)
        if self.on:
            log.info("The character channel is on (ARVEX_CHARACTER_CHANNEL).")
        return True

    @property
    def _profile(self) -> ch.Profile:
        assert self.profile is not None, "setup() first"
        return self.profile

    @property
    def _state(self) -> ChannelState:
        assert self.state is not None, "setup() first"
        return self.state

    def tier_for(self, request: tuple[str, str]) -> Tier:
        # Turning it on lets Claude calls run unattended every week, and a fresh batch on a week already made
        # costs up to 10 more calls: both need Dilshan's voice.
        if request[0] == "on" or (request[0] == "make" and self._week_full()):
            return Tier.CONFIRM
        return Tier.SAFE

    def _week_full(self) -> bool:
        return self.state is not None and self.state.week == self.week_now() and self.state.made >= self.per_week

    def match(self, text: str) -> tuple[str, str] | None:
        if self.profile is None:
            return None
        t = _plain(text, self.profile.name)
        if "byte" not in t:
            return None
        if m := _VOICE_TO.fullmatch(t):
            return ("voice_to", m.group("a") or m.group("b"))
        for kind, pattern in (("make", _MAKE), ("voice_next", _VOICE_NEXT), ("on", _ON), ("off", _OFF),
                              ("status", _STATUS), ("numbers", _NUMBERS), ("voice_is", _VOICE_IS)):
            if pattern.fullmatch(t):
                return (kind, "")
        return None

    async def run(self, ctx: SkillContext, request: tuple[str, str]) -> str:
        kind, value = request
        name = self._profile.name
        if kind == "make":
            return await self._make(ctx)
        if kind == "on":
            self.on = True
            log.info("The character channel was turned on by voice.")
            auto = self._autopilot(ctx)
            if auto is None or not auto.routine.on:
                return SAID_ON_NO_AUTO
            return SAID_ON.format(name=name, when=self._when(auto))
        if kind == "off":
            self.on = False
            log.info("The character channel was turned off by voice.")
            return SAID_OFF.format(name=name)
        if kind == "status":
            if not self.on:
                return SAID_STATUS_OFF
            auto = self._autopilot(ctx)
            if auto is None or not auto.routine.on:
                return SAID_STATUS_NO_AUTO
            return SAID_STATUS_ON.format(name=name, when=self._when(auto))
        if kind == "numbers":
            return SAID_NO_NUMBERS.format(name=name)
        if kind == "voice_is":
            return SAID_VOICE_IS.format(name=name, voice=self._state.voice)
        if kind == "voice_next":
            return await self._next_voice()
        return await self._voice_to(value)

    # -- the batch

    def _autopilot(self, ctx: SkillContext | None) -> Any:
        assistant = getattr(ctx, "assistant", None) or self._ctx.assistant
        return next((s for s in getattr(assistant, "skills", None) or [] if s.name == "autopilot"), None)

    def _when(self, auto: Any) -> str:
        """When the routine next starts the batch: "right away" when a slot is still due."""
        routine, now = auto.routine, self.clock()
        job = routine.job(KEY)
        schedule = job.schedule if job is not None else CHARACTER_SCHEDULE
        last = routine.state[KEY].last_slot if KEY in routine.state else None
        due = last is None or schedule.latest(now) > last
        return spoken_when(now if due else schedule.after(now), now)

    def week_now(self) -> str:
        return CHARACTER_SCHEDULE.latest(self.clock()).date().isoformat()

    async def _make(self, ctx: SkillContext) -> str:
        """"Make this week's character videos": the autopilot job, started now in the background."""
        if not self.on:
            return SAID_IS_OFF
        auto = self._autopilot(ctx)
        if auto is None:
            return SAID_CANT_START
        name, n, state = self._profile.name, self.per_week, self._state
        if state.week != self.week_now() or state.made == 0:
            said = SAID_MAKING.format(n=n, name=name)
        elif state.made < n:
            said = SAID_FINISHING.format(name=name, made=state.made, n=n, left=n - state.made)
        else:
            said = SAID_NEW_BATCH.format(n=n)
            self._fresh = True  # only a batch asked for by voice starts again on a full week
        outcome = await auto.routine.run_now(KEY)
        if outcome == STARTED:
            return said
        self._fresh = False
        if outcome == ALREADY_RUNNING:
            return SAID_RUNNING.format(name=name)
        return auto.outcome_line(KEY, outcome)

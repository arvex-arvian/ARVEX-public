"""What the autopilot skill hears and which answer it runs (#1745: moved out of autopilot.py)."""

from __future__ import annotations

from ..autopilot.oks import BY_HAND
from ..tools import Tier
from . import SkillContext
from .autopilot_phrases import (
    _CHECKS,
    _COUNTS,
    _DAY,
    _DOING,
    _DROP,
    _IS_ON,
    _LATER,
    _LOOSE,
    _MORE,
    _NICHE,
    _OFF,
    _OKS,
    _ON,
    _PLAN,
    _PLATFORM_NEWS,
    _PLATFORM_OFF,
    _PLATFORM_ON,
    _PLATFORMS_NEWS,
    _PLATFORMS_OFF,
    _PLATFORMS_RUN,
    _RUN,
    _SHORT,
    _SKIP,
    _SKIP_KEYS,
    _YES,
    FOLLOW_UP_SECONDS,
)
from .autopilot_spoken import _plain, platform_key


class AutopilotMatchMixin:
    """tier_for, match, _platform_request and run of AutopilotSkill (#1745)."""

    def tier_for(self, request: object) -> Tier:
        # Turning it on lets jobs run unattended, and a yes lets an item go out: both need Dilshan's voice.
        return Tier.CONFIRM if request in ("on", ("ok", "yes")) else Tier.SAFE

    def match(self, text: str) -> str | tuple[str, str] | None:
        t = _plain(text)
        if m := _RUN.fullmatch(t):
            return ("run", _CHECKS[m.group(1) or m.group(2)])
        if _NICHE.fullmatch(t):
            return ("niche", "latest")
        if _SHORT.fullmatch(t):
            return ("run", "short")
        if _OKS.fullmatch(t):
            return ("ok", "list")
        if _PLAN.fullmatch(t):
            return ("plan", "show")
        if m := _SKIP.fullmatch(t):
            return ("plan", "skip:" + _SKIP_KEYS[m.group(1)])
        if m := _MORE.fullmatch(t):
            return ("plan", f"shorts:{_COUNTS[m.group(1)]}")
        if found := self._platform_request(t):
            return found
        offered = self._offered
        self._offered = None  # an answer counts only as the very next thing said, within FOLLOW_UP_SECONDS
        if (offered is not None and offered[2] == self._turn - 1
                and (self.clock() - offered[1]).total_seconds() <= FOLLOW_UP_SECONDS):
            kind = next((i.kind for i in self.oks.waiting() if i.id == offered[0]), "")
            m = _YES.fullmatch(t)
            if m and (m.group(1) == kind or (m.group(1) == "do" and kind in BY_HAND)):
                self._offered = offered
                return ("ok", "yes")
            for answer, pattern in (("later", _LATER), ("drop", _DROP), ("loose", _LOOSE)):
                if pattern.fullmatch(t):
                    self._offered = offered
                    return ("ok", answer)
        if "autopilot" not in t:
            return None
        for request, pattern in (("on", _ON), ("off", _OFF), ("is_on", _IS_ON), ("doing", _DOING), ("day", _DAY)):
            if pattern.fullmatch(t):
                return request
        return None

    @staticmethod
    def _platform_request(t: str) -> tuple[str, str] | None:
        if _PLATFORMS_NEWS.fullmatch(t):
            return ("platforms", "news")
        if _PLATFORMS_RUN.fullmatch(t):
            return ("run", "platform_check")
        if _PLATFORMS_OFF.fullmatch(t):
            return ("platforms", "off_all")
        for request, pattern in (("news", _PLATFORM_NEWS), ("off", _PLATFORM_OFF), ("on", _PLATFORM_ON)):
            if m := pattern.fullmatch(t):
                heard = next(g for g in m.groups() if g)
                return ("platforms", f"{request}:{platform_key(heard)}")
        return None

    async def run(self, ctx: SkillContext, request: str | tuple[str, str]) -> str:
        if isinstance(request, tuple) and request[0] == "ok":
            return await self.answer_ok(request[1], ctx)
        if isinstance(request, tuple) and request[0] == "platforms":
            return await self.answer_platforms(request[1])
        if isinstance(request, tuple) and request[0] == "plan":
            return await self.answer_plan(request[1])
        if isinstance(request, tuple) and request[0] == "niche":
            return await self.niche_found()
        if isinstance(request, tuple):
            return await self.run_now(request[1])
        if request == "on":
            return await self.start()
        if request == "off":
            return self.stop()
        if request == "is_on":
            return self.is_on()
        if request == "day":
            return await self.day()
        return self.doing()

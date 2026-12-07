"""Is the laptop ready? The Remote Control keep-warm by voice (#1121).

"ARVEX, is the laptop ready?" / "is PRIVATE ready?" reads the heartbeats (arvex/watch/rc_warm.py): this PC's own
`data/rc_heartbeat.json` and the beats PRIVATE posted to `data/rc_beats.json`. A beat that is missing or over
5 minutes old is "I can't tell". "Stop keeping the laptop warm" / "keep the laptop warm" writes the switch to
`data/rc_keepwarm.json`, so it stays after a restart; PRIVATE gets it in the reply to its next beat. No network,
no Claude call. `ARVEX_RC_KEEPWARM=off` in `.env` always wins, and ARVEX says so rather than pretending.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from ..config import PROJECT_ROOT
from ..tools import Tier
from ..watch.rc_warm import (
    BEAT_FILE,
    BEATS_FILE,
    ENV_SWITCH,
    LAPTOPS,
    SETTING_FILE,
    Beat,
    env_off,
    read_beat,
    read_beats,
    read_setting,
    save_setting,
    say_ready,
)
from . import Skill, SkillContext, env_str, strip_fillers

log = logging.getLogger(__name__)

DATA = PROJECT_ROOT / "data"
_WHO = r"(?:the |my |both )?(?:laptops?|computers?)"
_STATUS = re.compile(r"(?:is|are) (?:the |my )?(?P<who>laptops?|private|dilshan)(?: laptop)? ready")
_OFF = re.compile(rf"stop keeping {_WHO} warm|(?:don ?t|do not) keep {_WHO} warm")
_ON = re.compile(rf"(?:keep|start keeping) {_WHO} warm")
_MAX_WORDS = 8

SAID_OFF = "Okay, both laptops stop restarting their sessions. PRIVATE hears it within a minute."
SAID_ON = "Okay, I'll keep both laptops' sessions running. PRIVATE hears it within a minute."
SAID_ALREADY_OFF = "Keep-warm is already off."
SAID_ALREADY_ON = "The laptops are already being kept warm."
SAID_ENV_OFF = "Keep-warm is switched off in the .env file on this PC, so I can't turn it on by voice."
SAID_SAVE_FAILED = "I couldn't save that, so nothing changed."


class LaptopReadySkill(Skill):
    name = "laptop_ready"

    def __init__(self, data_dir: Path | None = None,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.data_dir = data_dir or DATA
        self._now = now
        self._env_off = False

    def setup(self, ctx: SkillContext) -> bool:
        self._env_off = env_off(env_str(ENV_SWITCH, ""))
        return True

    def tier_for(self, request: object) -> Tier:
        """Keeping a remote door open (or shut) on the laptops is the owner's call: voice lock holds it."""
        return Tier.CONFIRM if request in ("on", "off") else Tier.SAFE

    def match(self, text: str) -> str | None:
        t = strip_fillers(text)
        if not t or len(t.split()) > _MAX_WORDS:
            return None
        if found := _STATUS.fullmatch(t):
            who = found["who"]
            return who.upper() if who in ("private", "dilshan") else "status"
        if _OFF.fullmatch(t):
            return "off"
        if _ON.fullmatch(t):
            return "on"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request in ("on", "off"):
            return await self._switch(request == "on")
        beats = await asyncio.to_thread(self._beats)
        laptops = LAPTOPS if request == "status" else (request,)
        return say_ready(beats, self._now(), laptops)

    def _beats(self) -> dict[str, Beat]:
        beats = read_beats(self.data_dir / BEATS_FILE)  # what the other laptops posted to this PC
        own = read_beat(self.data_dir / BEAT_FILE)
        if own is not None:
            beats[own.laptop] = own  # this PC's own file is the fresher word on itself
        return beats

    async def _switch(self, on: bool) -> str:
        if self._env_off:
            return SAID_ENV_OFF if on else SAID_ALREADY_OFF
        path = self.data_dir / SETTING_FILE
        if (await asyncio.to_thread(read_setting, path) is not False) == on:
            return SAID_ALREADY_ON if on else SAID_ALREADY_OFF
        try:
            await asyncio.to_thread(save_setting, path, on)
        except OSError as exc:
            log.warning("Couldn't save the keep-warm switch (%s)", type(exc).__name__)
            return SAID_SAVE_FAILED
        return SAID_ON if on else SAID_OFF

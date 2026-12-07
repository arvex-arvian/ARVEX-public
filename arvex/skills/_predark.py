"""Black at the click (#1996, Dilshan 24 Nov): `python -m arvex.skills._predark`, run by start-arvex before ARVEX loads.

All of this PC's route screens go black and the lights go off at once, so nobody sees ARVEX's windows come up one by
one. The black stays until ARVEX's own show takes it down (`release`, when the sand starts or the dark start ends), or
`LIMIT` seconds pass, or Esc twice. It never touches the desk: the desk moves only once ARVEX runs and can stop it.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

from ..config import PROJECT_ROOT, load_env_file
from . import SkillContext
from ._mode_screens import BlackScreens, black_rects
from ._sand_route import load_route

log = logging.getLogger("arvex.room_show")

FLAG = PROJECT_ROOT / "data" / "predark.flag"
LIMIT = 180.0  # PRIVATE may take 60 s to open, ARVEX 25-60 s to load, the desk about 33 s
POLL = 0.2


def release(flag: Path | None = None) -> None:
    """ARVEX's show has the screens now: the black from the click comes down."""
    try:
        (flag or FLAG).unlink(missing_ok=True)
    except OSError as exc:  # it then ends on its own limit
        log.info("Room show: couldn't end the black from the click (%s)", type(exc).__name__)


async def hold(black: BlackScreens, rects: list, flag: Path, limit: float = LIMIT, poll: float = POLL,
               clock: Callable[[], float] = time.monotonic) -> None:
    """Black on `rects` until the flag is gone or the limit; always cleared."""
    flag.parent.mkdir(parents=True, exist_ok=True)
    flag.write_text("black", encoding="utf-8")
    try:
        if not rects or await black.show(rects) == 0:
            return
        end = clock() + limit
        while flag.exists() and clock() < end:
            await asyncio.sleep(poll)
    finally:
        flag.unlink(missing_ok=True)
        await black.hide()
        await black.close()


async def lights_off() -> None:
    from .lights import LightsSkill

    lights = LightsSkill()
    lights.setup(SkillContext())
    if lights.enabled and lights.zones:
        await lights.player.all_off()


async def main() -> None:
    from ..monitors import list_monitors

    cfg = load_route()
    host = os.environ.get("ARVEX_SHOW_HOST", "").strip().lower()
    rects = list(black_rects(cfg, host, list_monitors(), ()).values())
    off = asyncio.create_task(asyncio.wait_for(lights_off(), 8.0))
    try:
        await hold(BlackScreens(), rects, FLAG)
    finally:
        await asyncio.gather(off, return_exceptions=True)


if __name__ == "__main__":
    load_env_file(PROJECT_ROOT / ".env")
    sys.exit(asyncio.run(main()))

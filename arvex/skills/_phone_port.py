"""The phone port's holder (#1097): when another program holds it, the phone server doesn't start, the log names the
program and ARVEX says so once. Face and voice keep running. ARVEX never stops the other program.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from .. import ports
from . import SkillContext

log = logging.getLogger("arvex.skills.phone")

SAY_TRIES = 30  # with SAY_GAP: up to about a minute for the face to connect after start-up
SAY_GAP = 2.0
SAY_TIMEOUT = 90.0  # one spoken line, including waiting for a turn that has just started to end


async def foreign_holder(port: int) -> ports.Holder | None:
    """Another program on the phone port, logged with its command line; None when free, ARVEX or unknown."""
    held = await asyncio.to_thread(ports.holder, port)
    if held is None or held.kind != ports.FOREIGN:
        return None
    log.error("The iPhone app can't start. %s", ports.holder_line(port, held))
    return held


async def log_holder(port: int) -> None:
    """After a failed bind, look again: something may have taken the port since the first look."""
    held = await asyncio.to_thread(ports.holder, port)
    if held is not None:
        log.error("%s", ports.holder_line(port, held))


async def say_when_ready(ctx: SkillContext, line: str, tries: int = SAY_TRIES, gap: float = SAY_GAP,
                         sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> bool:
    """Say `line` once ARVEX can (the assistant exists and the face is open). False if it never could.
    Only one try once the face is open: say() is also False when Dilshan cut in, and a retry would repeat it."""
    for _ in range(tries):
        say = getattr(ctx.assistant, "say", None)
        if say is not None and getattr(ctx.hub, "has_clients", False):
            try:
                if await asyncio.wait_for(say(line), SAY_TIMEOUT):
                    return True
            except asyncio.TimeoutError:
                pass
            log.warning("The phone address line wasn't said through (cut off, or ARVEX stayed busy)")
            return False
        await sleep(gap)
    log.warning("Couldn't say that the phone address is taken (the face never opened)")
    return False

"""The room show's lights (#1719): the lights skill plays the scenes, and turns them off for the dark start."""

from __future__ import annotations

import logging

from . import SkillContext
from ._show_ports import Which

log = logging.getLogger(__name__)


class SkillLights:
    """The lights skill (#1702) plays the scene: the same code as "wake scene" said aloud."""

    def __init__(self, ctx: SkillContext) -> None:
        self._ctx = ctx

    async def scene(self, name: Which) -> None:
        await self._run(("scene", name))

    async def off(self) -> None:
        await self._run(("off", ""))

    async def _run(self, request: tuple[str, str]) -> None:
        skills = getattr(self._ctx.assistant, "skills", None) or ()
        lights = next((s for s in skills if getattr(s, "name", "") == "lights"), None)
        if lights is None:
            raise RuntimeError("the lights skill is not running")
        said = await lights.run(self._ctx, request)
        log.info("Room show: lights: %s", said)  # its own words, so a scene that didn't play shows (#1996)

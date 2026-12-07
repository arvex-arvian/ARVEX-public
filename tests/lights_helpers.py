"""Fakes for the lights tests: a fake WLED adapter and an assistant with a real job manager. No network."""

from __future__ import annotations

import asyncio
from ipaddress import IPv4Address
from types import SimpleNamespace

from arvex.jobs import JobManager
from arvex.pause import ToolPause
from arvex.scenes import Scene, Step
from arvex.skills import SkillContext
from arvex.skills._lights_base import LightsUnavailable, Zone
from arvex.skills.lights import LightsSkill

ZONES = {"desk": Zone("desk", IPv4Address("192.168.1.60"), 0, (0, 149)),
         "shelf": Zone("shelf", IPv4Address("192.168.1.61"))}
RED, BLUE = {"on": True, "col": [[255, 0, 0]]}, {"on": True, "col": [[0, 0, 255]]}


class FakeLights:
    """Records what reached each zone. `down` zones raise, `hang` zones never answer."""

    def __init__(self, down: tuple[str, ...] = (), hang: tuple[str, ...] = ()) -> None:
        self.down, self.hang = set(down), set(hang)
        self.calls: list[tuple] = []

    async def _call(self, zone: Zone, what: object) -> None:
        if zone.name in self.hang:
            await asyncio.sleep(3600)
        if zone.name in self.down:
            raise LightsUnavailable("down")
        self.calls.append((zone.name, what))

    async def apply(self, zone: Zone, state: dict) -> None:
        await self._call(zone, state)

    async def off(self, zone: Zone) -> None:
        await self._call(zone, "off")


def scene(name: str = "party", steps: tuple = ((RED, 0.2), (BLUE, 0.2)), **kw) -> Scene:
    return Scene(name, (name + " mode",), tuple(Step({"all": s}, hold) for s, hold in steps), **kw)


def build(adapter: FakeLights | None = None, scenes: dict | None = None, zones: dict | None = None) -> LightsSkill:
    skill = LightsSkill(adapter or FakeLights(), ZONES if zones is None else zones,
                        {"party": scene()} if scenes is None else scenes)
    assert skill.setup(SkillContext()) is True
    return skill


def assistant_ctx(max_jobs: int = 8) -> SkillContext:
    pause = ToolPause()
    return SkillContext(assistant=SimpleNamespace(jobs=JobManager(max_jobs=max_jobs, pause=pause), pause=pause))

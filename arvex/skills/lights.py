"""The desk lights and their scenes (#1702): "party mode", "dance", "wake scene", "sleep scene", "lights off",
"what scenes do you have", "find the lights".

The strips hang off WLED controllers on the home network, named as zones in `config/lights_zones.json`
(`_lights_base.py`). Scenes are JSON files in `config/scenes/` (`arvex/scenes.py`, `docs/scenes.md`). ARVEX
answers these itself, with no Claude call. The first frame goes out while ARVEX answers, capped at about a second
so a controller that is off can't slow the reply, and the rest of a scene runs as a background job: "lights off",
a new scene or the kill switch ("ARVEX, stop") ends it. Changing the lights is SAFE: nothing on the PC changes and
"lights off" undoes it. The desk part of a scene waits for the desk control (#1664).

Split for size: settings, lines and the zones file in `_lights_base.py`, the network in `_lights_wled.py`,
playing in `_lights_player.py`, the phrases in `_lights_voice.py`. A zone with a `mac` is checked and, when the
router moved it, found again by `_lights_find.py` (#2059; network reads in `_lights_net.py`, the saved address in
`_lights_store.py`, the spoken answer in `_lights_report.py`).
"""

from __future__ import annotations

import logging
from pathlib import Path

from ..jobs import TooManyJobs
from ..pause import ToolsPaused
from ..scenes import ALL_ZONES, SCENES_DIR, Scene, load_scenes
from . import Skill, SkillContext, env_bool, env_float, env_str
from ._lights_base import (
    BUSY,
    FOUND_FILE,
    FRAME_SLACK,
    LIGHTS_OFF,
    MAX_TIMEOUT,
    MIN_TIMEOUT,
    NO_ANSWER,
    NO_SCENE,
    NO_SCENES,
    NOT_SET,
    NOTHING_TO_PLAY,
    PAUSED,
    ROOT_DIR,
    SCENE_ON,
    SCENES,
    SOME_FAILED,
    SWITCHED_OFF,
    TIMEOUT,
    ZONES_FILE,
    Zone,
    join_names,
    load_zones,
)
from ._lights_find import ControllerFinder
from ._lights_player import ScenePlayer
from ._lights_report import find_reply
from ._lights_voice import lights_command, scene_phrases
from ._lights_wled import LightsAdapter, WledAdapter

log = logging.getLogger(__name__)


class LightsSkill(Skill):
    name = "lights"

    def __init__(self, adapter: LightsAdapter | None = None, zones: dict[str, Zone] | None = None,
                 scenes: dict[str, Scene] | None = None, zones_file: Path | None = None,
                 finder: ControllerFinder | None = None) -> None:
        self.adapter = adapter
        self.finder = finder
        self.zones = zones
        self.scenes = scenes
        self.zones_file = zones_file
        self.enabled = True
        self.player: ScenePlayer | None = None
        self._phrases: dict[str, str] = {}

    def setup(self, ctx: SkillContext) -> bool:
        self.enabled = env_bool("ARVEX_LIGHTS", True)
        try:
            timeout = min(max(env_float("ARVEX_LIGHTS_TIMEOUT", TIMEOUT), MIN_TIMEOUT), MAX_TIMEOUT)
        except ValueError:
            log.warning("ARVEX_LIGHTS_TIMEOUT is not a number; using %.1f s", TIMEOUT)
            timeout = TIMEOUT
        if self.scenes is None:
            self.scenes = load_scenes(_from_root(env_str("ARVEX_LIGHTS_SCENES", "")) or SCENES_DIR)
        self._phrases = scene_phrases(self.scenes)
        if not self.enabled:
            log.info("Light control is switched off (ARVEX_LIGHTS); light commands will say so")
            self.zones = {}
        elif self.zones is None:
            self.zones = self._read_zones()
        if self.adapter is None:
            self.adapter = WledAdapter(timeout)
        if self.finder is None and any(zone.mac for zone in self.zones.values()):
            self.finder = ControllerFinder(FOUND_FILE, search=env_bool("ARVEX_LIGHTS_FIND", True))  # #2059
        self.player = ScenePlayer(self.adapter, self.zones, timeout + FRAME_SLACK, self.finder)
        for scene in self.scenes.values():
            unknown = {z for step in scene.steps for z in step.zones if z != ALL_ZONES} - set(self.zones)
            if self.zones and unknown:
                log.warning("Scene %s names zones that aren't set up: %s", scene.name, ", ".join(sorted(unknown)))
        return True  # with no lights the commands still answer, so they never go to Claude

    def _read_zones(self) -> dict[str, Zone]:
        path = self.zones_file or _from_root(env_str("ARVEX_LIGHTS_ZONES", "")) or ZONES_FILE
        try:
            zones = load_zones(path)
        except (OSError, ValueError) as exc:
            log.warning("No lights: could not use %s (%s)", path.name, exc)
            return {}
        if zones is None:
            log.info("No lights: %s still holds the example zones (see docs/scenes.md)", path.name)
            return {}
        return zones

    def match(self, text: str):
        return lights_command(text, self._phrases, set(self.scenes or ()))

    async def run(self, ctx: SkillContext, request) -> str:
        kind, name = request
        if kind == "list":
            names = sorted(self.scenes or ())
            return SCENES.format(names=join_names(names)) if names else NO_SCENES
        if not self.enabled:
            return SWITCHED_OFF
        if not self.zones:
            return NOT_SET
        if kind == "find":  # read-only, so a scene that is playing carries on
            results = await self.finder.check_all(self.zones) if self.finder is not None else []
            return find_reply(results, self.zones, self.finder is not None and self.finder.search)
        jobs = getattr(ctx.assistant, "jobs", None)
        await self.player.stop(jobs)  # one scene at a time: anything new ends the one playing
        if kind == "off":  # also while tools are paused: it only ever turns things off
            sent, failed = await self.player.all_off()
            return _with_failed(LIGHTS_OFF, failed) if sent else NO_ANSWER
        scene = (self.scenes or {}).get(name)
        if scene is None:
            return NO_SCENE
        pause = getattr(ctx.assistant, "pause", None)
        if pause is not None and pause.paused:
            return PAUSED
        return await self._play(jobs, scene)

    async def _play(self, jobs: object, scene: Scene) -> str:
        if scene.desk is not None:
            log.info("Scene %s: desk steps are not available yet, so the desk stays put", scene.name)
        sent, failed = await self.player.frame(scene.steps[0])
        if not sent:
            return NO_ANSWER if failed else NOTHING_TO_PLAY
        if len(scene.steps) > 1 or scene.loop:
            try:
                self.player.start(jobs, scene)
            except ToolsPaused:
                return PAUSED
            except TooManyJobs:
                return BUSY
        return _with_failed(SCENE_ON.format(name=scene.name.replace("_", " ").capitalize()), failed)

    async def close(self) -> None:
        if self.player is not None:
            await self.player.stop(None)


def _from_root(setting: str) -> Path | None:
    """A path setting; a relative one is from the ARVEX folder, wherever ARVEX was started from."""
    return (ROOT_DIR / setting) if setting else None


def _with_failed(line: str, failed: list[Zone]) -> str:
    if not failed:
        return line
    return SOME_FAILED.format(line=line.rstrip("."), zones=join_names([z.spoken for z in failed]))

"""Air Control (#1209): "turn air control on" and ARVEX follows your hand with the mouse (see arvex/aircontrol.py).

Off at every start, owner's voice only: Claude gets no tool for it, like the camera (#97). It needs the camera
switch on and never runs while it is off. Stops, from any cause, release the webcam, tell the face and say the
hand-back line. The words are in `_air_control_words.py`, the worker's side in `_air_control_events.py`.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from pathlib import Path

from ..aircontrol import AirControl, AirSetupError, screen_rect
from ..pause import TOOLS_PAUSED_MESSAGE
from ..tools import Tier
from ..tools.camera import CameraPrefs
from . import Skill, SkillContext, env_bool, env_str
from ._air_control_events import AirControlEvents
from ._air_control_words import (
    ALREADY_ON,
    ANNOUNCE,
    CAMERA_OFF,
    DISABLED,
    HAND_BACK,
    PAUSED,
    RESUMED,
    SETUP_LINES,
    WHEN_OFF,
    match_air,
    status_line,
)

log = logging.getLogger(__name__)

DEFAULT_MODEL = "data/models/hand_landmarker.task"
# The mouse is taken when the announcement has finished, or after this long at most (making the audio plus
# saying the ~5 s line). Longer than the architect's 8 s, so a slow voice never has the cursor move mid-line.
ARM_WAIT_SECONDS = 12.0
QUIT_SAY_SECONDS = 4.0  # the hand-back line on quit gets this long, so shutdown never hangs on it


class AirControlSkill(AirControlEvents, Skill):
    name = "air_control"
    arm_wait = ARM_WAIT_SECONDS  # tests shorten it

    def __init__(self, factory: Callable[..., AirControl] | None = None,
                 desktop: Callable[[], object] | None = None) -> None:
        self._factory = factory or AirControl
        self._desktop = desktop or screen_rect
        self._enabled = True
        self._model = Path(DEFAULT_MODEL)
        self._worker: AirControl | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ctx: SkillContext | None = None
        self._prefs: CameraPrefs | None = None
        self._tasks: set[asyncio.Task] = set()

    def setup(self, ctx: SkillContext) -> bool:
        self._enabled = env_bool("ARVEX_AIR_CONTROL", True)
        self._model = Path(env_str("ARVEX_AIR_CONTROL_MODEL", DEFAULT_MODEL) or DEFAULT_MODEL)
        return True  # registered even when off, so "turn air control on" can say why it can't

    def tier_for(self, request: str) -> Tier:
        """It takes over the mouse and opens the camera, so only Dilshan's own voice may start or resume it."""
        return Tier.CONFIRM if request in ("on", "resume") else Tier.SAFE

    def match(self, text: str) -> str | None:
        return match_air(text)

    @property
    def running(self) -> bool:
        return self._worker is not None and self._worker.running

    async def run(self, ctx: SkillContext, request: str) -> str:
        self._ctx = ctx
        if request == "ask":
            return status_line(self._worker.mode if self.running and self._worker is not None else "off")
        if request == "on":
            return await self._turn_on(ctx)
        worker = self._worker
        if worker is None or not worker.running:
            return WHEN_OFF[request]
        if request == "off":
            await asyncio.to_thread(worker.stop, "voice")
            return HAND_BACK
        worker.set_paused(request == "pause")
        return PAUSED if request == "pause" else RESUMED

    async def _turn_on(self, ctx: SkillContext) -> str:
        if not self._enabled:
            return DISABLED
        if self.running:
            return ALREADY_ON
        if getattr(getattr(ctx.assistant, "pause", None), "paused", False):  # stop hotkey, until "resume tools"
            return TOOLS_PAUSED_MESSAGE
        prefs = self._camera_prefs(ctx)
        if prefs is None or not prefs.enabled:
            return CAMERA_OFF
        self._loop = asyncio.get_running_loop()
        worker: AirControl | None = None

        def changed(mode: str, reason: str) -> None:
            self._changed(worker, mode, reason)

        try:
            worker = self._factory(prefs.index, self._model, self._desktop(), self._should_run, changed)
            self._prefs, self._worker = prefs, worker
            prefs.busy = "air control"  # look_through_camera answers "busy" while the worker owns the webcam
            await asyncio.to_thread(worker.start)
        except AirSetupError as exc:
            self._release_camera()
            log.info("Air Control can't start: %s", exc.kind)
            return SETUP_LINES.get(exc.kind, SETUP_LINES["deps"])
        except Exception as exc:  # the camera driver or the model library raising must not end the turn
            self._release_camera()
            log.warning("Air Control failed to start (%s)", type(exc).__name__)
            return SETUP_LINES["camera"]
        self._spawn(self._arm_after_speech(worker))
        return ANNOUNCE

    @staticmethod
    def _camera_prefs(ctx: SkillContext) -> CameraPrefs | None:
        skills = getattr(ctx.assistant, "skills", None) or []
        camera = next((s for s in skills if getattr(s, "name", "") == "camera"), None)
        prefs = getattr(camera, "prefs", None)
        return prefs if isinstance(prefs, CameraPrefs) else None

    def _release_camera(self) -> None:
        if self._prefs is not None:
            self._prefs.busy = ""
        self._worker = None

    async def _arm_after_speech(self, worker: AirControl) -> None:
        """Owner rule: the mouse is taken only after the announcement has been spoken."""
        hub = self._ctx.hub if self._ctx is not None else None
        started = time.monotonic()
        spoke = False
        while worker.running and time.monotonic() - started < self.arm_wait:
            if getattr(hub, "state", "") == "speaking":
                spoke = True
            elif spoke:
                break
            await asyncio.sleep(0.1)
        if worker.running:
            worker.arm()

    async def close(self) -> None:
        worker = self._worker
        was_running = worker is not None and worker.running
        if worker is not None:
            await asyncio.to_thread(worker.stop, "quit")
        for task in list(self._tasks):
            task.cancel()
        assistant = self._ctx.assistant if self._ctx is not None else None
        if was_running and assistant is not None:  # owner rule: say the mouse is handed back, even on quit
            try:
                await asyncio.wait_for(assistant.say(HAND_BACK), QUIT_SAY_SECONDS)
            except Exception as exc:  # shutting down: a line that can't be spoken is only logged
                log.info("Air Control's hand-back line wasn't spoken on quit (%s)", type(exc).__name__)

"""Webcam vision (#97): the look_through_camera tool and "turn the camera on/off".

The camera is off unless ARVEX_WEBCAM=true or the owner says "turn the camera on". Claude gets no tool
to switch it on, so text in a photo, a web page or an email can't. The voice change lasts until restart.
"""

from __future__ import annotations

import logging
import re

from ..tools import Tool
from ..tools.camera import CameraPrefs, CameraTool, FfmpegCamera
from . import Skill, SkillContext, env_bool, env_int

log = logging.getLogger(__name__)

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|now)\b")
_CAM = r"(?:the |my )?(?:web ?)?cam(?:era)?"
_ON = re.compile(rf"(?:(?:turn|switch) {_CAM} on|{_CAM} on|enable {_CAM})")
_OFF = re.compile(rf"(?:(?:turn|switch) {_CAM} off|{_CAM} off|disable {_CAM})")
_ASK = re.compile(rf"is {_CAM} (?:on|off|enabled)")


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


class CameraSkill(Skill):
    name = "camera"

    def __init__(self) -> None:
        self.prefs = CameraPrefs()

    def setup(self, ctx: SkillContext) -> bool:
        self.prefs.enabled = env_bool("ARVEX_WEBCAM", False)
        self.prefs.index = max(0, env_int("ARVEX_WEBCAM_INDEX", 0))
        return True  # registered even when off, so Claude can say how to turn it on

    def tools(self) -> list[Tool]:
        return [CameraTool(FfmpegCamera(self.prefs.index), self.prefs)]

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _ON.fullmatch(t):
            return "on"
        if _OFF.fullmatch(t):
            return "off"
        if _ASK.fullmatch(t):
            return "ask"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request == "ask":
            return "Yes, it's on." if self.prefs.enabled else "No, it's off."
        want = request == "on"
        if self.prefs.enabled == want:
            return "It's already on." if want else "It's already off."
        self.prefs.enabled = want
        log.info("Camera turned %s by voice", "on" if want else "off")
        return "Camera on. I'll only look when you ask." if want else "Camera off."

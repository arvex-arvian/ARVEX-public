"""Meetingport's spoken lines, the words it answers to, and opening the real camera (#1473)."""

from __future__ import annotations

import asyncio
import logging
import re
import threading

from ..meetingport.face import FaceRenderer
from ..meetingport.pump import FramePump
from ..meetingport.vcam import open_obs_camera
from ..meetingport.webcam import FPS, HEIGHT, WIDTH, FfmpegStream
from . import SkillContext, strip_fillers

log = logging.getLogger("arvex.skills.meetingport")  # the skill's own logger, as before the split

DEFAULT_HOTKEY = "ctrl+alt+m"
SWEEP_SECONDS = 0.5  # while covered, how often a newly opened browser mic is muted
SAY_TIMEOUT = 30.0

SAID_COVER = "Covering you. Your mic is off."
SAID_COVER_ENDPOINT = "Covering you. I can't hear you now, so press Control Alt M when you're back."
SAID_COVER_MIC_ON = "Covering you, but your mic is still on."
SAID_ALREADY_COVERED = "I'm already covering you."
SAID_BACK = "Welcome back. You're live."
SAID_BACK_MUTED = "Welcome back. You're live, and still muted."
SAID_ALREADY_LIVE = "You're already live."
SAID_ASK_COVERED = "Yes, I'm covering you."
SAID_ASK_LIVE = "No, you're live."
SAID_ASK_LIVE_MUTED = "No, you're live, but your mic is still muted."
SAID_MIC_STUCK = "Your mic is still muted. Press Control Alt M to try again."
SAID_NO_DRIVER = "The meeting camera isn't installed."
SAID_NO_WEBCAM = "I can't reach your webcam."
SAID_ON = "Meeting camera on."
SAID_OFF = "Meeting camera off. Your webcam is free."
SAID_ALREADY_OFF = "The meeting camera is already off."

_EXTRA = ("can you", "could you", "will you", "would you", "now", "right now", "for a bit", "for a minute")
_COVER = re.compile(r"cover (?:for )?me|take my seat")
_BACK = re.compile(r"(?:i ?m|i am) back")
_ASK = re.compile(r"am i (?:covered|live)")
_MCAM = r"(?:the )?meeting ?(?:camera|cam)"
_ON = re.compile(rf"(?:turn|switch) {_MCAM} on|(?:turn|switch) on {_MCAM}|{_MCAM} on")
_OFF = re.compile(rf"(?:turn|switch) {_MCAM} off|(?:turn|switch) off {_MCAM}|{_MCAM} off")


def _plain(text: str) -> str:
    return strip_fillers(text.replace("’", "'").replace("'", ""), _EXTRA)


def open_real_pump(index: int) -> FramePump:  # pragma: no cover  (needs the driver and a webcam)
    """The virtual camera first (the more likely to be missing), then the webcam. Raises VcamMissing or
    WebcamMissing, and leaves nothing open when it does."""
    vcam = open_obs_camera(WIDTH, HEIGHT, FPS)
    stream = FfmpegStream(index)
    try:
        stream.open()
    except BaseException:
        vcam.close()
        raise
    pump = FramePump(stream, FaceRenderer(WIDTH, HEIGHT), vcam)
    pump.start()
    return pump


def _release_late(opening: asyncio.Future) -> None:
    """A camera that finished opening after nobody wanted it any more: close it, off the event loop."""
    if opening.cancelled() or opening.exception() is not None:
        return
    log.info("Meetingport: the camera opened too late; releasing it")
    threading.Thread(target=opening.result().close, name="arvex-meetingport-release", daemon=True).start()


class MeetingportVoice:
    """`MeetingportSkill`'s voice command: what was said, and what it does."""

    # -- the voice command

    def match(self, text: str) -> str | None:
        t = _plain(text)
        if _COVER.fullmatch(t):
            return "cover"
        if _BACK.fullmatch(t):
            # Only while covering (or retrying a stuck mic): otherwise it stays the wake-up phrase and small talk.
            return "back" if self.state == "covered" or self.mic_stuck else None
        if _ASK.fullmatch(t):
            return "ask"
        if _OFF.fullmatch(t):
            return "off"
        if _ON.fullmatch(t):
            return "on"
        return None

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request == "ask":
            if self.state == "covered":
                return SAID_ASK_COVERED
            return SAID_ASK_LIVE_MUTED if self.mic_stuck else SAID_ASK_LIVE
        if request == "cover":
            return await self.cover()
        if request == "back":
            return await self.back()
        if request == "off":
            return await self.turn_off()
        return await self.turn_on()

    def after_turn(self, turn) -> None:
        if turn.handled_by == self.name:
            self._spoken.set()  # "welcome back" has been said: the mic may come back now

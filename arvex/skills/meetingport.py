"""Meetingport phase 1 (#1473): "ARVEX, cover me" puts ARVEX's face in the meeting and mutes the mic for it.

With ARVEX_MEETINGPORT=true, ARVEX feeds the "OBS Virtual Camera" that Google Meet can pick: Dilshan's live
webcam, or ARVEX's particle face while it covers him. "Cover me" / "cover for me" / "take my seat" mutes the
browser's mic, then crossfades to the face; "I'm back" crossfades to the webcam, says so, and only then puts
the mic back exactly as it was (so the meeting never hears ARVEX's reply). "Am I covered?" says which.
The hotkey (ARVEX_MEETINGPORT_HOTKEY, Ctrl+Alt+M) toggles it silently, and works when ARVEX can't hear him.
"Turn the meeting camera off/on" gives the webcam back (its light goes off) until restart or until it's on again.

Claude gets no tool for this, so text in a page or an email can't switch it. Video stays in memory on this PC:
no frame is logged, saved or sent anywhere. See `arvex/meetingport/` for the parts.

The lines and words are in `_meetingport_words`, the switching in `_meetingport_switch`; their names are
re-exported here.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..hotkey import register_hotkey
from ..meetingport import webcam as webcam_mod
from ..meetingport.mic import DEFAULT_APPS, MODES, SAVED_FILE, MicGuard, make_mixer
from ..meetingport.vcam import VcamMissing
from ..meetingport.webcam import WebcamMissing
from . import Skill, SkillContext, env_bool, env_int, env_str
from ._meetingport_switch import MeetingportSwitch
from ._meetingport_words import (  # noqa: F401  (re-exported: callers import them from here)
    _ASK,
    _BACK,
    _COVER,
    _EXTRA,
    _MCAM,
    _OFF,
    _ON,
    DEFAULT_HOTKEY,
    SAID_ALREADY_COVERED,
    SAID_ALREADY_LIVE,
    SAID_ALREADY_OFF,
    SAID_ASK_COVERED,
    SAID_ASK_LIVE,
    SAID_ASK_LIVE_MUTED,
    SAID_BACK,
    SAID_BACK_MUTED,
    SAID_COVER,
    SAID_COVER_ENDPOINT,
    SAID_COVER_MIC_ON,
    SAID_MIC_STUCK,
    SAID_NO_DRIVER,
    SAID_NO_WEBCAM,
    SAID_OFF,
    SAID_ON,
    SAY_TIMEOUT,
    SWEEP_SECONDS,
    MeetingportVoice,
    _plain,
    _release_late,
    open_real_pump,
)

log = logging.getLogger(__name__)

MIC_TIMEOUT = 2.0  # seconds for one mute or unmute (COM)
MIC_RETRY_WAIT = 0.5  # seconds before the one retry of an unmute that failed
OPEN_TIMEOUT = 20.0  # seconds to open the virtual camera and the webcam (device listing, two tries)
SPOKEN_WAIT = 20.0  # after "I'm back", the longest the mic waits for the reply to finish before coming back


class MeetingportSkill(MeetingportSwitch, MeetingportVoice, Skill):
    name = "meetingport"

    def __init__(self, mic: MicGuard | None = None, opener: Callable[[int], Any] | None = None) -> None:
        self.mic = mic
        self.opener = opener or open_real_pump
        self.pump: Any = None  # a FramePump while the meeting camera runs
        self.state = "off"  # off, live, covered, unavailable
        self.reason = ""  # unavailable: "driver" or "webcam"
        self.how = "none"  # how the mic is muted while covered: app, endpoint, none
        self.was_muted = False
        self.mic_stuck = False  # back, but the unmute failed: the hotkey and "I'm back" try it again
        self.wanted = True  # "turn the meeting camera off" makes it False until it's turned on again
        self.index = 0
        self.hotkey = DEFAULT_HOTKEY
        self._ctx: SkillContext | None = None
        self._lock = asyncio.Lock()  # one switch at a time: voice, hotkey, start-up and close
        self._unhook: Callable[[], None] | None = None
        self._tasks: set[asyncio.Task] = set()
        self._sweeper: asyncio.Task | None = None
        self._restore: asyncio.Task | None = None
        self._spoken = asyncio.Event()
        self._closed = False  # quitting: nothing opens the webcam again

    # -- start and stop

    def setup(self, ctx: SkillContext) -> bool:
        if not env_bool("ARVEX_MEETINGPORT", False):
            return False
        self._ctx = ctx
        self.hotkey = env_str("ARVEX_MEETINGPORT_HOTKEY", DEFAULT_HOTKEY)
        try:
            self.index = max(0, env_int("ARVEX_WEBCAM_INDEX", 0))
        except ValueError:
            log.warning("ARVEX_WEBCAM_INDEX isn't a whole number; Meetingport uses camera 0.")
        if self.mic is None:
            apps = tuple(a.strip().lower() for a in env_str("ARVEX_MEETINGPORT_APPS", ",".join(DEFAULT_APPS))
                         .split(",") if a.strip())
            mode = env_str("ARVEX_MEETINGPORT_MIC", "app").lower()
            if mode not in MODES:
                log.warning("ARVEX_MEETINGPORT_MIC must be one of %s; using app.", ", ".join(MODES))
                mode = "app"
            db_path = getattr(ctx.settings, "db_path", None)
            saved = Path(db_path).parent / SAVED_FILE if db_path else None
            self.mic = MicGuard(make_mixer(), apps or DEFAULT_APPS, saved, mode)
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return True  # no loop (a test): start() is called by hand
        self._unhook = register_hotkey(self.hotkey, self._on_hotkey, loop)
        self._spawn(self.start())
        return True

    async def _open(self) -> bool:
        """Open the meeting camera if it isn't running. Call with the lock held. True when it runs."""
        if self.pump is not None and self.pump.running:
            return True
        await self._shut()
        if self._closed:
            return False
        opening = asyncio.ensure_future(asyncio.to_thread(self.opener, self.index))
        try:
            pump = await asyncio.wait_for(asyncio.shield(opening), OPEN_TIMEOUT)
        except VcamMissing as exc:
            log.warning("Meetingport: the meeting camera can't open (%s). Install OBS 26+ and pyvirtualcam.", exc)
            await self._set("unavailable", "driver")
            return False
        except (WebcamMissing, asyncio.TimeoutError) as exc:
            opening.add_done_callback(_release_late)  # a timed-out open that finishes later must not hold the webcam
            log.warning("Meetingport: the webcam can't open (%s)", type(exc).__name__)
            await self._set("unavailable", "webcam")
            return False
        except asyncio.CancelledError:  # quitting while it opens
            opening.add_done_callback(_release_late)
            raise
        if self._closed:
            await asyncio.to_thread(pump.close)
            return False
        self.pump = pump
        webcam_mod.share(pump.source)
        await self._set("live")
        return True

    # -- the mic (its timeouts are read here, where tests set them)

    async def _mic_call(self, call: Callable[[], Any], fallback: Any) -> Any:
        try:
            return await asyncio.wait_for(asyncio.to_thread(call), MIC_TIMEOUT)
        except asyncio.TimeoutError:
            log.warning("Meetingport: the mic didn't answer in time")
            return fallback

    async def _restore_after_reply(self) -> None:
        """Unmute once the "welcome back" line has been spoken, so the meeting never hears ARVEX."""
        try:
            await asyncio.wait_for(self._spoken.wait(), SPOKEN_WAIT)
        except asyncio.TimeoutError:
            pass
        async with self._lock:
            if self.state == "covered":  # covered again meanwhile: keep the mic off
                return
            ok = await self._mic_call(self.mic.restore, False)
            if not ok:
                log.warning("Meetingport: the mic didn't come back; trying once more")
                await asyncio.sleep(MIC_RETRY_WAIT)
                ok = await self._mic_call(self.mic.restore, False)
            self.mic_stuck = not ok
        if not ok:
            log.warning("Meetingport: the mic is still muted after coming back")
            await self._say(SAID_MIC_STUCK)

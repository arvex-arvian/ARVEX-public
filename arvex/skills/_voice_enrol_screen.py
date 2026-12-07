"""What the voice enrolment screen sees and hears: face messages, clicks and spoken commands (#255).

`voice_enrol.EnrolSession` builds on this; its `__init__` sets the state used here.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
import time
from dataclasses import dataclass

import numpy as np

log = logging.getLogger("arvex.skills.voice_enrol")  # the skill's own logger, as before the split

COMMAND_WAIT_SECONDS = 6.0  # one listen for "ready", "cancel"...
TRANSCRIBE_TIMEOUT = 15.0

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|now)\b")
_COMMANDS = {  # what is said while the screen is open -> the action it means; anything else is ignored
    "ready": "record", "i'm ready": "record", "im ready": "record", "start": "record", "go": "record",
    "redo": "record", "again": "record", "try again": "record", "do it again": "record",
    "more": "more", "record more": "more", "record 3 more": "more",
    "cancel": "cancel", "close that": "cancel", "close": "cancel", "stop": "cancel", "never mind": "cancel",
}


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s']", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


def spoken_action(text: str) -> str | None:
    """The screen action a few spoken words mean, or None. Matched here, so these words never reach Claude."""
    return _COMMANDS.get(_plain(text))


class _Closed(Exception):
    """The screen closed before it finished: cancelled, idle too long, or the face went away."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class _Step:
    action: str  # "record", "more", "cancel" or "upload"
    audio: np.ndarray | None = None


class EnrolScreen:
    """The face and voice side of one run of the screen."""

    # --- what the face sees ---------------------------------------------------
    async def send(self, phase: str, **fields) -> None:
        message = {"type": "enrol", "phase": phase, **fields}
        self.hub.enrol = None if phase in ("done", "closed") else message  # a reloaded face rebuilds from this
        await self.hub.broadcast(message)

    async def show_state(self, state: str, detail: str = "") -> None:
        with contextlib.suppress(Exception):
            await self.hub.set_state(state, detail)

    async def wait_close(self) -> None:
        """Hold the screen (an error or "needs packages" message) until Close, "close that" or idle."""
        with contextlib.suppress(_Closed):
            await self.wait_for()

    def stop_warming(self) -> None:
        if self._warm is not None:
            self._warm.cancel()

    # --- what the face and the voice can ask for --------------------------------
    def face_action(self, message: dict) -> None:
        action = message.get("action")
        if action == "redo":
            action = "record"
        if action in ("record", "more", "cancel"):
            self._offer(_Step(action))

    async def accept_upload(self, audio: np.ndarray) -> bool:
        if not self._take_upload:
            return False
        return self._offer(_Step("upload", audio))

    def _offer(self, step: _Step) -> bool:
        try:
            self.actions.put_nowait(step)
        except asyncio.QueueFull:
            return False
        return True

    async def _listen_command(self) -> _Step | None:
        """Listen once for a spoken command. The audio is only transcribed here, locally, then dropped."""
        heard = await self.assistant.capture(COMMAND_WAIT_SECONDS)
        if heard is None:
            return None
        try:
            text = await asyncio.wait_for(self.assistant.transcriber.transcribe(heard.audio), TRANSCRIBE_TIMEOUT)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.debug("Couldn't read a voice command during enrolment", exc_info=True)
            return None
        action = spoken_action(text)
        return _Step(action) if action else None

    def _drain(self) -> None:
        """Forget clicks made while a clip was recording, so a double-click on Record can't start the next line.
        A Cancel is kept: he meant it, and it closes the screen at the next wait."""
        queued = []
        while not self.actions.empty():
            queued.append(self.actions.get_nowait())
        for step in queued:
            if step.action == "cancel":
                self.actions.put_nowait(step)

    async def wait_for(self, *allowed: str) -> _Step:
        """The next face click or spoken command among `allowed` (an upload counts as "upload"). Closes on idle."""
        deadline = time.monotonic() + self.idle_seconds
        getter = asyncio.create_task(self.actions.get())
        voice: asyncio.Task | None = None
        try:
            while True:
                if time.monotonic() > deadline:
                    raise _Closed("idle")
                if not getattr(self.hub, "has_clients", True):
                    raise _Closed("no face")
                if voice is None and self.assistant.can_listen:
                    voice = asyncio.create_task(self._listen_command())
                await asyncio.wait({getter, *([voice] if voice else [])}, timeout=1.0,
                                   return_when=asyncio.FIRST_COMPLETED)
                step = None
                if getter.done():
                    step, getter = getter.result(), asyncio.create_task(self.actions.get())
                elif voice is not None and voice.done():
                    task, voice = voice, None
                    try:
                        step = task.result()
                    except Exception:
                        log.debug("Listening for a voice command failed", exc_info=True)
                        await asyncio.sleep(0.5)  # don't spin on a microphone that keeps failing
                if step is None:
                    continue
                if step.action == "cancel":
                    raise _Closed("cancel")
                if step.action in allowed:
                    return step
        finally:  # the microphone must be free for the next clip
            for task in (getter, voice):
                if task is not None and not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

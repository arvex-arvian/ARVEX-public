"""Clips and the opening music, the side screens' sand on waking, and waiting for the next turn (#1854, stage 6
of #1630).

`OPENING_WAIT_SECONDS`, `OPENING_PLAY_TIMEOUT` and `NOTES_POLL_SECONDS` live on `arvex.assistant` and are read
through `_assistant()` at run time, so a test that patches them there still reaches this code.
"""

from __future__ import annotations

import asyncio
import logging

from ..hub import IDLE, NOTES
from ..startup.opening_wait import opening_may_play
from .constants import OFF, WAKE
from .helpers import _assistant
from .types import Event

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class PlaybackMixin:
    """`Assistant` methods that play sound, replay the side screens' sand and wait for the next turn."""

    async def _play_clip(self, audio: bytes, text: str, timeout: float) -> bool:
        """hub.play, with the own-voice filter told when ARVEX starts and stops making sound."""
        self.own_voice.clip_started(text)
        try:
            return await self.hub.play(audio, text, timeout=timeout)
        finally:  # also when stopped or cut off
            self.own_voice.clip_ended()

    async def _play_opening(self, launch: bool = False) -> None:
        """Play the opening music, at launch once the face is open. Never stops ARVEX starting."""
        if self.opening is None:
            return
        try:
            audio = await self.opening.audio()
            if audio is None:
                return
            if launch:
                await self.hub.set_state(IDLE)
                if not await opening_may_play(self.skills):
                    return
                if not self.hub.has_clients:
                    try:
                        await asyncio.wait_for(self.hub.connected.wait(), _assistant().OPENING_WAIT_SECONDS)
                    except asyncio.TimeoutError:
                        log.info("The face didn't open in time, so ARVEX started without its opening music.")
                        return
            if not await self._play_clip(audio, "", _assistant().OPENING_PLAY_TIMEOUT):
                log.info("The opening music wasn't played (no face, stopped, or sound blocked).")
        except Exception:  # music is a nicety: a failure here must not stop ARVEX
            log.warning("The opening music failed", exc_info=True)

    async def _replay_screens(self) -> None:
        """Play the sand across the side screens again, and tell the face when it flows in.

        Side screens that are still open pick the sweep up from /health (web/screen.js); if none
        is open any more they are reopened with it.
        """
        await asyncio.to_thread(self.screens.replay)
        self.hub.sand = self.screens.screens_sweep()
        sweep = self.screens.face_sweep()
        await self.hub.broadcast({"type": "sand", **sweep} if sweep else {"type": "sand"})

    async def _wait_for_activation(self) -> Event:
        self._face_reopening = False  # only the first reply after waking from close-all waits for the face
        if self.notes is not None:
            await self.hub.set_state(NOTES, "paused" if self.notes.paused else "")
        else:
            await self.hub.set_state(IDLE)
        self._set_mode(WAKE if self.wake is not None and self._wake_on else OFF)
        while True:
            if self.notes is not None:
                reason = self.notes.expired()
                if reason is not None:
                    return Event("notes_end", reason)
                try:
                    event = await asyncio.wait_for(self.events.get(), _assistant().NOTES_POLL_SECONDS)
                except asyncio.TimeoutError:
                    continue
            else:
                event = await self.events.get()
            if event.kind not in ("stop", "barge"):
                return event

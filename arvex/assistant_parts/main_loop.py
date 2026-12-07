"""The main loop: the opening music at launch, then one turn after another (#1853, stage 5 of #1630).

`TV_DUCK_TIMEOUT` lives on `arvex.assistant` and is read through `_assistant()` at run time.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from ..skills._show_desk import attended_start
from ..skills._show_room import room_show_of
from ..startup.show_start import when_windows_up
from .constants import OFF, WAKE
from .helpers import _assistant, _cancel, _log_task_failure
from .types import Event

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class MainLoopMixin:
    """`Assistant.run` and the opening music that starts it."""

    # --- main loop ------------------------------------------------------
    async def run(self) -> None:
        if self.voice_lock is not None and self._lock_mode() != "off":
            self.voice_lock.start_warm_up()  # load the voiceprint and model now, not on the first command
        if self.mic is not None:
            self._tasks.append(asyncio.create_task(self._mic_router(), name="arvex-mic"))
            self.enrol_own_voice()
        try:
            await self._tv_duck_call("recover")  # a turn a crash or kill cut short: before the opening music
            if show := room_show_of(self.skills):  # in the background: nothing waits for it (#1719)
                desk = attended_start()  # read now, before this run's own lifeline marks change it
                start = show.start_later(when_windows_up, desk)  # once the windows are up (#1982)
                start.add_done_callback(_log_task_failure)  # an error there is logged, never lost
                self._tasks.append(start)
            pending = await self._opening_or_event(launch=True)
            while True:
                event = pending or await self._wait_for_activation()
                # The show goes down alongside the listen, never before it (#85). Typed and phone asks don't duck.
                duck = (asyncio.create_task(asyncio.to_thread(self.tv_duck.duck), name="arvex-tv-duck")
                        if self.tv_duck is not None and event.kind in ("wake", "listen") else None)
                keep_duck = False
                try:
                    async with self._turn_lock:
                        pending = await self._handle(event)
                    # A cut-in by voice or hotkey is the next turn: the show stays down rather than jump up and back.
                    keep_duck = pending is not None and pending.kind in ("wake", "listen")
                except Exception:  # one bad exchange must never stop ARVEX
                    log.exception("Conversation turn failed")
                    pending = None
                    self._set_mode(OFF)
                    with contextlib.suppress(Exception):
                        await self.hub.stop_audio()
                    with contextlib.suppress(Exception):
                        await self.hub.send_error("Something went wrong on my side. Please try again.")
                finally:  # reply done and follow-up closed, "Arvex, stop", an error, a timeout or shutdown
                    if duck is not None:
                        with contextlib.suppress(Exception):
                            await asyncio.wait_for(duck, _assistant().TV_DUCK_TIMEOUT)
                    if not keep_duck:
                        await self._tv_duck_call("restore")
        finally:
            if self._notes_runner is not None:
                self._notes_runner.abort()
                self._notes_mic = None
            for task in self._tasks:
                task.cancel()
            await self._tv_duck_call("restore")  # last: it may wait up to TV_DUCK_TIMEOUT

    async def _tv_duck_call(self, step: str) -> None:
        """Run the TV duck's `recover` or `restore` in a worker thread, with a timeout (#85). Never raises,
        except to let a cancel through."""
        if self.tv_duck is None:
            return
        with contextlib.suppress(Exception):  # TvDuck logs its own errors; this is only the timeout
            await asyncio.wait_for(asyncio.to_thread(getattr(self.tv_duck, step)), _assistant().TV_DUCK_TIMEOUT)

    async def _opening_or_event(self, launch: bool = False) -> Event | None:
        """Play the opening music, but let the hotkey, wake word or typing cut it short and be handled.

        Returns the event that cut in, or None once the music is done. Esc just stops the music.
        """
        music = asyncio.create_task(self._play_opening(launch))
        waiter = asyncio.create_task(self.events.get())
        self._set_mode(WAKE if self.wake is not None else OFF)  # so saying "Arvex" over the music is heard too
        self._noise.freeze()  # the music isn't the room: learning it would skew the next listen
        try:
            done, _ = await asyncio.wait({music, waiter}, return_when=asyncio.FIRST_COMPLETED)
            if music in done:
                await self._cancel_waiter(waiter)
                return None
            await _cancel(music)
            await self.hub.stop_audio()
            event = waiter.result()
            return None if event.kind == "stop" else event
        finally:  # also on shutdown
            self._noise.thaw()
            music.cancel()
            waiter.cancel()

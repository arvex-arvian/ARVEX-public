"""Public triggers (hotkey, typed and phone asks, Stop, the kill switch, alerts) and the face's messages (#1853,
stage 5 of #1630).

`MAX_ASK_CHARS`, `MAX_SAYS_WAITING`, `SAY_WAIT_SECONDS`, `TTS_TIMEOUT` and `SPOKEN_FACE` are read from
`arvex.assistant` through `_assistant()` at run time, so a test that patches them there still reaches this code.
"""

from __future__ import annotations

import asyncio
import logging
import time

from ..hub import IDLE, SPEAKING
from ..text import clean_for_speech
from ..tts import estimate_audio_seconds
from .constants import OFF
from .helpers import _assistant, log_face_speed
from .types import Event

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class TriggersMixin:
    """`Assistant` methods that are safe to call from the event loop, and the face's messages."""

    # --- public triggers (safe to call from the event loop) -------------
    def trigger(self) -> None:
        """Start listening now, as if the wake word was heard (hotkey or click)."""
        self._post(Event("listen"))

    def _post(self, event: Event) -> None:
        """Queue an event for the main loop, or for the confirmation question that is waiting."""
        (self._confirm_events if self._confirm_events is not None else self.events).put_nowait(event)

    @property
    def current_turn(self) -> str:
        """The id of the /api/ask turn running now, or "" (the PC mic, the face, the phone's socket)."""
        return self._turn_id

    def ask(self, text: str, trigger: str = "typed", turn: str = "", brief: bool = False) -> None:
        text = text.strip()[:_assistant().MAX_ASK_CHARS]
        if text:
            self._post(Event("ask", text, trigger=trigger, turn=turn, brief=brief))

    def stop(self) -> None:
        self._urgent_stop_soon()  # a moving desk stops now, not when the turn gets to the event (#1664)
        self._post(Event("stop"))

    def stop_everything(self) -> None:
        """The kill switch (hotkey or face button): cuts in like typed text and runs "emergency stop"."""
        self.events.put_nowait(Event("ask", "emergency stop", trigger="internal"))

    def resume_tools(self) -> None:
        self.events.put_nowait(Event("ask", "resume tools", trigger="internal"))

    def seconds_since_heard(self) -> float | None:
        """Seconds since the user last used the wake word, hotkey or typed to ARVEX; None if never."""
        if self._last_heard is None:
            return None
        return time.monotonic() - self._last_heard

    async def say(self, text: str) -> bool:
        """Speak an alert once ARVEX is idle. False if it could not be spoken (caller falls back)."""
        if not self.hub.has_clients or self._says_waiting >= _assistant().MAX_SAYS_WAITING:
            return False
        self._says_waiting += 1
        try:
            await asyncio.wait_for(self._turn_lock.acquire(), _assistant().SAY_WAIT_SECONDS)
        except asyncio.TimeoutError:
            return False
        finally:
            self._says_waiting -= 1
        previous = self._mode
        try:
            audio = await asyncio.wait_for(self.synthesizer.synthesize(clean_for_speech(text)),
                                           _assistant().TTS_TIMEOUT)
            self._set_mode(OFF)  # mute the mic so ARVEX doesn't hear its own alert
            await self.hub.set_state(SPEAKING)
            try:
                return await self._play_clip(audio, text, estimate_audio_seconds(audio) + 10.0)
            finally:
                await self.hub.set_state(IDLE)
        except Exception as exc:
            log.warning("Speaking an alert failed: %s", type(exc).__name__)
            return False
        finally:
            self._set_mode(previous)  # unmuting starts the echo guard
            self._drop_wake_events()
            self._turn_lock.release()

    @property
    def can_listen(self) -> bool:
        return self.mic is not None and self.transcriber is not None

    def _tell_confirmation(self, message: dict) -> None:
        """Send a confirm / confirm_done event to the face and phones; a failure is logged, never raised."""
        def done(task: asyncio.Future) -> None:
            if not task.cancelled() and task.exception() is not None:
                log.warning("Confirmation event not sent: %s", type(task.exception()).__name__)

        asyncio.ensure_future(self.hub.broadcast(message)).add_done_callback(done)

    async def _on_ui_message(self, message: dict) -> None:
        kind = message.get("type")
        if kind == "confirm_deny":
            # Cancels the open question like Escape; a stale or wrong id does nothing. It can never approve.
            current = self.confirmer.current_id
            if current is not None and message.get("id") == current and self._confirm_events is not None:
                self._confirm_events.put_nowait(Event("stop"))
        elif kind == "trigger":
            self.trigger()
        elif kind == "ask":
            remote = bool(message.get("remote"))
            # Only a turn the phone server opened can be tagged; anything else asking for a tag is a plain ask.
            turn = message.get("turn") if remote and self.hub.turns.is_open(message.get("turn")) else ""
            self.ask(str(message.get("text", "")), "remote" if remote else "typed", turn,
                     bool(turn) and bool(message.get("brief")))
        elif kind == "stop":
            self.stop()
        elif kind == "stop_all":
            self.stop_everything()
        elif kind == "resume":
            self.resume_tools()
        elif kind == "websearch":
            await self._set_web_search(bool(message.get("enabled")))
        elif kind == "face_shown" and self.self_state is not None:
            face = message.get("face")
            # What is really showing; anything else is ignored, never shown to Claude.
            if isinstance(face, str) and face in _assistant().SPOKEN_FACE:
                self.self_state.face = face
        elif kind == "playing":
            self._face_reports_playing = True
            # Only for the clip being played: a slow face's or a second face's late "playing" for an older one
            # would start the wait-out before this clip is heard.
            if not self._clip_playing and message.get("id") == self.hub.playing_clip:
                self._clip_playing = True
                self._barge.start_clip()  # the start of the clip is waited out from when it is heard
        elif kind == "fps":
            log_face_speed(message)
        elif kind == "panel" and isinstance(message.get("name"), str):
            self.hub.note_panel(message["name"], bool(message.get("open")))  # the face opened or closed one by hand
        elif kind == "reset":
            self.brain.reset()
            await self.hub.send_transcript("system", "Conversation cleared.")

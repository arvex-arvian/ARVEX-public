"""ARVEX's own controls: face, voice, screens, console, sleep, interruptions, opening, memory page and phone
quick actions (#1786, stage 4 of #1630).

The `SAID_*` lines and `TTS_PREFETCH` live on `arvex.assistant` and are read through `_assistant()` at run time,
as are the voice clone's lines: only the assistant and main may import `arvex.voiceclone` (test_voiceclone).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging

from ..brain import ToolOutcome
from ..commands import face_reply, preset_reply
from ..console import SAID_CONSOLE_FAILED, SAID_CONSOLE_NO_SCREEN
from ..hub import IDLE
from ..memory import SAID_MEMORY_OFF, SAID_PAGE_CLOSED, SAID_PAGE_OPEN
from ..screens import SAID_ALL_OFF, SAID_CANT_CLOSE_ALL
from ..voiceid import SpeakerCheck, SpeakerResult
from .helpers import _assistant, _cancel, _log_task_failure
from .types import TurnTiming

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class ControlsMixin:
    """`Assistant` methods behind ARVEX's own controls and the phone's quick actions."""

    # --- ARVEX's own controls ---------------------------------------------
    # The fixed spoken commands above and Claude's control tools (arvex/tools/controls.py) both
    # end up here, so a loose wording does exactly what the fixed phrase does. Each returns what
    # ARVEX says.
    async def control_face(self, design: str) -> str:
        await self.hub.set_face(design)
        if self.self_state is not None and design != "next":
            self.self_state.face = design  # "next" is reported back by the face page
        return face_reply(design)

    async def control_voice(self, choice: str) -> str:
        """"normal", "own", "next" or a preset key."""
        said = await self._change_voice(choice)
        self.enrol_own_voice()  # rebuilds ARVEX's voiceprint only if the voice really changed
        return said

    def _voice_key(self) -> str:
        preset = getattr(self.synthesizer, "preset", None)
        return f"{getattr(self.synthesizer, 'engine', 'edge')}:{preset.key if preset is not None else ''}"

    def enrol_own_voice(self) -> None:
        """In the background, build the voiceprint of ARVEX's current voice for the own-voice filter (#252)."""
        key = self._voice_key()
        self.own_voice.set_voice(key)  # the old voiceprint stops counting now, not when the new one is ready
        if not self.own_voice.has_verifier:
            return
        task = asyncio.create_task(self.own_voice.enrol_self(self.synthesizer.synthesize, key), name="arvex-own-voice")
        task.add_done_callback(_log_task_failure)
        self._tasks.append(task)

    async def _change_voice(self, choice: str) -> str:
        if choice == "next" and getattr(self.synthesizer, "next_is_own", lambda: False)():
            choice = "own"  # Dilshan's voice is the last stop in the "change voice" round
        if choice in ("normal", "own"):
            if not hasattr(self.synthesizer, "use"):
                return _assistant().SAID_VOICE_FIXED
            if not self.synthesizer.use("clone" if choice == "own" else "edge"):
                return _assistant().NOT_SET_UP
            if self.self_state is not None:
                self.self_state.engine = self.synthesizer.engine
            return _assistant().USING_CLONE if choice == "own" else _assistant().USING_STOCK
        if not hasattr(self.synthesizer, "use_preset"):
            return _assistant().SAID_VOICE_FIXED
        preset = self.synthesizer.use_preset(choice)
        if preset is None:
            return _assistant().NO_LOCAL_VOICE
        if self.self_state is not None:  # a preset also leaves the cloned voice
            self.self_state.engine = getattr(self.synthesizer, "engine", "edge")
        return preset_reply(preset)

    async def control_screens(self, mode: str) -> str:
        if mode == "off":  # every screen, the face too, once the reply is spoken; "Arvex" opens them again
            if self.close_windows is None or self.open_windows is None:
                return SAID_CANT_CLOSE_ALL
            self._hide_requested = self._sleep_requested = True
            return SAID_ALL_OFF
        said = await asyncio.to_thread(self.screens.change, mode)  # starts browsers
        if self.self_state is not None:
            self.self_state.screens = self.screens.mode
        return said

    async def control_console(self, action: str) -> str:
        if self.console is None:
            return _assistant().SAID_NO_CONSOLE
        said = await asyncio.to_thread(getattr(self.console, action))  # moves windows
        if self.self_state is not None and said not in (SAID_CONSOLE_FAILED, SAID_CONSOLE_NO_SCREEN):
            self.self_state.console = action
        return said

    async def control_sleep(self) -> str:
        self._sleep_requested = True  # once the reply is spoken
        return _assistant().SAID_SLEEP

    async def control_interruptions(self, on: bool) -> str:
        self.barge_in = on
        if self.self_state is not None:
            self.self_state.barge_in = on
        return _assistant().SAID_INTERRUPTIONS_ON if on else _assistant().SAID_INTERRUPTIONS_OFF

    async def control_opening(self, request: str) -> str:
        if self.opening is None:
            return _assistant().SAID_NO_OPENING
        said = self.opening.change(request)
        self._preview_opening = self.opening.enabled  # so the music just chosen is heard straight away
        return said

    async def control_memory_page(self, open_page: bool) -> str:
        if self.memory is None:
            return SAID_MEMORY_OFF
        await self.hub.set_panel("memory", open_page)
        return SAID_PAGE_OPEN if open_page else SAID_PAGE_CLOSED

    async def quick_action(self, name: str, args: dict, prefix: str = "") -> ToolOutcome | None:
        """A phone quick action (#115): one tool call through the brain's only path, as source "phone", with the
        phone's voice check (unknown, remote), so a CONFIRM tool is asked about at the PC (`prefix` first) and
        voice lock refuses it as it refuses a typed phone ask. None when busy: a turn is running, a question is
        open, or another quick action holds the turn lock. Never waits for the lock."""
        if self._turn_lock.locked() or self.confirmer.pending or self.brain is None:
            return None
        async with self._turn_lock, self._own_voice():
            check = SpeakerCheck.done(SpeakerResult("unknown", "remote", None, "no_audio"))
            outcome = await self.brain.run_tool(name, args, source="phone", speaker=check, confirm_prefix=prefix)
            if outcome.status == "declined" and self.confirmer.last_result == "timeout":
                outcome.status = "no_answer"  # silence at the PC, not a no
            return outcome

    @contextlib.asynccontextmanager
    async def _own_voice(self):
        """A voice for lines spoken outside a turn (a phone quick action's confirm question): the same speaker
        a reply uses, so the confirmer can say its question and then listen. Without it nothing is spoken and
        every CONFIRM tool from the phone ends as "no answer"."""
        queue: asyncio.Queue = asyncio.Queue()
        slots = asyncio.Semaphore(_assistant().TTS_PREFETCH)
        voice_down = asyncio.Event()
        timing = TurnTiming(None, None)
        timing.log_voice = lambda: None  # not a turn: "how fast are you today?" never counts it
        speaker = asyncio.create_task(self._speaker(queue, slots, timing))

        def speak_line(sentence: str, done: asyncio.Future) -> None:
            queue.put_nowait((sentence, asyncio.create_task(self._synthesize(sentence, slots, voice_down)), done))

        self._speak_inline, self._flush_reply = speak_line, None
        try:
            yield
            queue.put_nowait(None)
            await speaker
        finally:
            self._speak_inline = None
            await _cancel(speaker)
            while not queue.empty():
                item = queue.get_nowait()
                if item is not None:
                    item[1].cancel()
            with contextlib.suppress(Exception):
                await self.hub.set_state(IDLE)

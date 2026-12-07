"""Thinking and speaking one reply, the web search switch, the reply's sources and a guest's reply (#1855, stage 7
of #1630).

`FACE_REOPEN_WAIT_SECONDS`, `TTS_PREFETCH`, `FIRST_CLAUSE_WORDS` and `TURN_FALLBACK` live on `arvex.assistant` and
are read through `_assistant()` at run time.
"""

from __future__ import annotations

import asyncio
import logging
import time

from ..guest import ALREADY_ON, GUEST_ASKS, GUEST_MODE_REFUSED, guest_command
from ..heard import Checked
from ..hub import THINKING
from ..skills import find_skill, run_skill
from ..text import CodeFenceFilter, SentenceChunker, clean_for_speech
from ..voiceid import SpeakerCheck
from .constants import OFF
from .helpers import _assistant, _cancel, describe_error
from .types import TurnTiming

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class ThinkMixin:
    """`Assistant` methods that stream a reply into speech and show where it came from."""

    async def _think_and_speak(self, text: str, line: str | None = None, limits: Checked | None = None,
                               check: SpeakerCheck | None = None, guest: bool = False) -> None:
        self._set_mode(OFF)
        self._preview_opening = False  # a preview from a reply that was cut off is not owed later
        self._sleep_requested = False  # nor is sleep
        self._hide_requested = False  # nor closing every screen
        if text:
            await self.hub.send_transcript("user", text)
        await self.hub.set_state(THINKING)
        if self._face_reopening:
            self._face_reopening = False
            if not self.hub.has_clients:  # without the face the reply can't be heard
                try:
                    await asyncio.wait_for(self.hub.connected.wait(), _assistant().FACE_REOPEN_WAIT_SECONDS)
                except asyncio.TimeoutError:
                    log.info("The face didn't open again in time; replying anyway.")

        queue: asyncio.Queue[tuple[str, asyncio.Task] | None] = asyncio.Queue()
        # Synthesise a few sentences ahead of the one playing, not the whole reply at once.
        slots = asyncio.Semaphore(_assistant().TTS_PREFETCH)
        voice_down = asyncio.Event()  # set once a sentence fails twice: skip the voice for the rest
        self._turn_what = "brain"
        if getattr(self.brain, "last_turn_tools", None):
            self.brain.last_turn_tools = []  # a built-in command or a skill answers without the brain resetting it
        if getattr(self.brain, "last_turn_calls", None):
            self.brain.last_turn_calls = []  # the same, so the timing line never shows the last turn's calls
        if getattr(self.brain, "last_turn_kind", None):
            self.brain.last_turn_kind = None  # nor the last turn's kind
        if getattr(self.brain, "last_brain", None):
            self.brain.last_brain = ""  # set again by whichever brain answers this turn (#40)
        self._turn_router_ms = None
        if self.speed is not None:
            self.speed.start()
        timing = TurnTiming(self._heard_at, self._transcribed_at, speed=self.speed, what=lambda: self._turn_what,
                            calls=lambda: list(getattr(self.brain, "last_turn_calls", None) or []),
                            router_ms=lambda: self._turn_router_ms,
                            kind=lambda: getattr(self.brain, "last_turn_kind", None))
        self._heard_at = self._transcribed_at = None
        speaker = asyncio.create_task(self._speaker(queue, slots, timing))
        fences = CodeFenceFilter()
        chunker = SentenceChunker(first_clause_words=_assistant().FIRST_CLAUSE_WORDS)
        spoken: list[str] = []

        def speak_line(sentence: str, done: asyncio.Future) -> None:
            # A line of ARVEX's own (a confirmation question): in order, not part of the answer.
            task = asyncio.create_task(self._synthesize(sentence, slots, voice_down))
            queue.put_nowait((sentence, task, done))

        def enqueue(sentence: str, reply: bool = True) -> None:
            sentence = clean_for_speech(sentence)
            if sentence and reply and self._confirm_events is not None:
                return  # a filler line must not play over the confirmation window
            if sentence:
                if reply:
                    spoken.append(sentence)
                    timing.first_words = timing.first_words or time.monotonic()
                if self._turn_id:
                    return  # an /api/ask turn is for the phone: no voice in an empty room, the subtitles still show
                queue.put_nowait((sentence, asyncio.create_task(self._synthesize(sentence, slots, voice_down))))

        def flush_reply() -> None:
            # Words still held back ("Opening it.") are spoken before the question, not after it.
            for sentence in [*chunker.feed(fences.flush()), *chunker.flush()]:
                enqueue(sentence)

        self._speak_inline, self._flush_reply = speak_line, flush_reply

        try:
            try:
                async for delta in self._reply(text, line, limits, check, guest):
                    if self._confirm_events is not None:  # the tool filler during a question: it would play after
                        log.debug("Dropped %d chars of reply text during a confirmation", len(delta))  # (#1962)
                        continue
                    for sentence in chunker.feed(fences.feed(delta)):
                        enqueue(sentence)
                        await self._show_partial(" ".join(spoken))
                for sentence in chunker.feed(fences.flush()):
                    enqueue(sentence)
                for sentence in chunker.flush():
                    enqueue(sentence)
            except Exception as exc:  # API key, network, rate limits...
                log.exception("Claude request failed")
                timing.failed = True
                message = describe_error(exc)
                await self.hub.send_error(message)
                enqueue(message, reply=False)  # spoken, but not shown as part of the answer
                if self._turn_id and not spoken:
                    spoken.append(message)  # the phone gets the reason in words too
            if self._turn_id:  # before the speaker is awaited, so the Shortcut never waits for PC playback
                self.hub.turns.finish(self._turn_id, " ".join(spoken) or _assistant().TURN_FALLBACK)
            queue.put_nowait(None)
            await speaker
            self._turn_reply = " ".join(spoken)
            timing.record(voiced=False)  # a phone or typed turn with no voice, or one whose voice failed
            timing.log_calls()
            await self.hub.send_transcript("assistant", " ".join(spoken), final=True)
            await self._send_brain(guest)
            if self._preview_opening:  # so the music just chosen is heard straight away
                self._preview_opening = False
                await self._play_opening()
        finally:
            self._speak_inline = self._flush_reply = None
            await _cancel(speaker)
            while not queue.empty():
                item = queue.get_nowait()
                if item is not None:
                    item[1].cancel()

    async def _send_brain(self, guest: bool) -> None:
        """Which brain answered, and whether Claude is out of reach, for the face's corner badge (#40)."""
        who = getattr(self.brain, "last_brain", "")
        if guest or who not in ("claude", "local", "backup"):
            return
        retry_at, now = getattr(self.brain, "_claude_retry_at", 0.0), getattr(self.brain, "monotonic", time.monotonic)
        await self.hub.broadcast({"type": "brain", "who": who, "offline": who != "claude" and now() < retry_at})

    async def _set_web_search(self, enabled: bool) -> None:
        if hasattr(self.brain, "web_search"):
            self.brain.web_search = enabled
        await self.hub.send_websearch(enabled)

    async def _send_sources(self) -> None:
        """Show where the answer came from. A face problem must never spoil the spoken reply."""
        items = self.brain.public_sources() if hasattr(self.brain, "public_sources") else []
        if not items:
            return
        try:
            await self.hub.send_sources(items)
        except Exception:
            log.warning("Sources update failed", exc_info=True)

    async def _guest_reply(self, text: str, limits: Checked | None, speaker: SpeakerCheck | None):
        """A guest turn (#132): the guest-mode commands and the coin skill locally, anything else to the guest brain."""
        command = guest_command(text)
        if command is not None:  # no API call; only the owner's voice changes it
            user = getattr(self.brain, "user_name", "Dilshan")
            yield GUEST_MODE_REFUSED.format(user_name=user) if command == "off" else (
                ALREADY_ON if command == "on" else GUEST_ASKS)
            return
        found = find_skill([s for s in self.skills if s.guest_ok], text)
        if found is not None:
            skill, request = found
            async for piece in run_skill(skill, self.skill_context, request):
                yield piece
            return
        if limits is not None and limits.safe_only:
            yield limits.prefix + " "
        async for delta in self.brain.reply(text, speaker=speaker, guest=True):
            yield delta

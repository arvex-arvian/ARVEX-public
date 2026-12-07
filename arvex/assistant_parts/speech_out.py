"""Speech out: the face's subtitle, synthesising a sentence and the speaker that plays them (#1786, stage 4 of #1630).

`TTS_TIMEOUT`, `TTS_RETRY_SECONDS` and `VOICE_FAILED` live on `arvex.assistant` (tests patch the first two there)
and are read through `_assistant()` at run time.
"""

from __future__ import annotations

import asyncio
import logging

from ..hub import SPEAKING
from ..tts import estimate_audio_seconds
from .constants import BARGE, TALK
from .helpers import _assistant
from .types import TurnTiming, VoiceUnavailable

log = logging.getLogger("arvex.assistant")  # the moved code keeps logging under the old name


class SpeechOutMixin:
    """`Assistant` methods that turn a reply into speech and play it."""

    async def _show_partial(self, text: str, final: bool = False) -> None:
        """Update the face's subtitle without letting a face error look like a Claude error."""
        try:
            await self.hub.send_transcript("assistant", text, final=final)
        except Exception:
            log.warning("Subtitle update failed", exc_info=True)

    async def _synthesize(self, sentence: str, slots: asyncio.Semaphore, voice_down: asyncio.Event) -> bytes:
        # The speaker frees the slot once this sentence has played.
        await slots.acquire()
        if voice_down.is_set():  # don't keep the user waiting on a voice that already failed this reply
            raise VoiceUnavailable
        try:
            return await asyncio.wait_for(self.synthesizer.synthesize(sentence), _assistant().TTS_TIMEOUT)
        except Exception:  # often a dropped connection to the voice service
            log.warning("Text-to-speech failed; trying once more.", exc_info=True)
        await asyncio.sleep(_assistant().TTS_RETRY_SECONDS)
        try:
            return await asyncio.wait_for(self.synthesizer.synthesize(sentence), _assistant().TTS_TIMEOUT)
        except Exception:
            voice_down.set()
            raise

    async def _speaker(self, queue: asyncio.Queue, slots: asyncio.Semaphore, timing: TurnTiming) -> None:
        started = warned = False
        while True:
            item = await queue.get()
            if item is None:
                return
            sentence, synth, *rest = item
            done = rest[0] if rest else None  # set once the line has played, for a confirmation question
            played = False
            try:
                try:
                    audio = await synth  # _synthesize bounds each try with TTS_TIMEOUT
                except Exception as exc:
                    if not isinstance(exc, VoiceUnavailable):
                        log.exception("Text-to-speech failed again for a %d-character sentence", len(sentence))
                    if not warned:  # once per reply; the answer stays on the face as text
                        warned = True
                        await self.hub.send_error(_assistant().VOICE_FAILED)
                    continue
                if not started:
                    started = True
                    timing.log_voice()
                    await self.hub.set_state(SPEAKING)
                if done is not None and self._confirm_events is None:
                    continue  # answered before it played (Escape, typed text): don't ask it now
                if done is None:
                    self._heard_reply.append(sentence)
                else:
                    self._question_started = True
                if self.barge_in and self.can_listen and done is None:  # over a question hear() opens the mic next
                    self._set_mode(BARGE)
                    self._barge.start_clip()
                    self._clip_playing = not self._face_reports_playing
                elif self.can_listen and self.wake is not None and self._wake_on:
                    self._set_mode(TALK)  # with interruptions off, "Arvex, stop" still works (#655)
                played = await self._play_clip(audio, sentence, estimate_audio_seconds(audio) + 10.0)
            finally:
                slots.release()
                if done is not None and not done.done():
                    done.set_result(played)

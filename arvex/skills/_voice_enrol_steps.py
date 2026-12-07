"""The steps of the voice enrolment screen: record the lines, save once, then test "Hello ARVEX" (#255)."""

from __future__ import annotations

import asyncio
import contextlib
import logging

import numpy as np

from ..voiceid import SAMPLE_RATE, check_clip, enrol_audio, estimate_noise_floor, score_voice, speech_seconds, strength
from ._voice_enrol_screen import EnrolScreen

log = logging.getLogger("arvex.skills.voice_enrol")  # the skill's own logger, as before the split

SENTENCES = (
    "What's the weather looking like this afternoon?",
    "Remind me to call the bank on Thursday at half past nine.",
    "The quick brown fox jumps over the lazy dog by the river.",
    "Turn the lights down and play something calm, please.",
    "How long will it take to drive to the airport tonight?",
    "Six thick thistle sticks, and a bright yellow umbrella.",
)
EXTRA_SENTENCES = (  # for a Weak result: "Record 3 more"
    "Open my calendar and tell me what's on tomorrow morning.",
    "Every evening, a cool breeze drifts through the busy streets.",
    "Pause the music, I'll be back in a minute or two.",
)
CLIP_WAIT_SECONDS = 8.0  # how long a clip waits for him to start talking
TEST_MIN_SPEECH_SECONDS = 0.8  # "Hello ARVEX" shorter than this is said again
MAX_STEP_TRIES = 3  # after this many misses on one line the screen shows advice
MAX_TESTS = 2  # "Hello ARVEX" is checked at most this many times (once more after "Record 3 more")
CLIP_GAP = np.zeros(SAMPLE_RATE // 4, dtype=np.float32)  # between clips, so they don't run together

SAID_STRONG = "Got it. I'll know your voice now."
SAID_OK = "Got it. A few more lines later would sharpen it."
SAID_WEAK = "That's the best I can do in here. Try somewhere quieter later."


class EnrolSteps(EnrolScreen):
    """The steps of one run of the screen, in order."""

    # --- the steps --------------------------------------------------------------
    async def record_clip(self, minimum: float | None = None) -> tuple[str, np.ndarray | None]:
        """Record one clip: (result word, audio). Nothing is recorded before this is called."""
        await self.send("recording")
        await self.show_state("listening")
        try:
            heard = await self.assistant.capture(CLIP_WAIT_SECONDS)
        finally:
            await self.show_state("thinking", "checking")
        self._drain()
        if heard is None:
            return "too_quiet", None  # nobody started talking
        result = check_clip(heard.audio, heard.noise_floor, self.cfg, minimum)
        return result, heard.audio

    async def read_lines(self, lines: tuple[str, ...], first: int, total: int) -> None:
        """Walk the sentences in `lines` (numbered from `first`); each good clip is added to `self.clips`."""
        self._take_upload = first == 1
        for offset, sentence in enumerate(lines):
            n = first + offset
            await self.send("step", n=n, total=total, sentence=sentence)
            await self.show_state("idle")
            tries = 0
            while True:
                step = await self.wait_for("record", "upload")
                if step.action == "upload":
                    if await self.use_upload(step.audio):
                        return
                    continue
                self._take_upload = False
                result, audio = await self.record_clip()
                advice = result != "great" and tries + 1 >= MAX_STEP_TRIES  # a few misses: the screen suggests a fix
                await self.send("result", n=n, result=result, **({"advice": True} if advice else {}))
                await self.show_state("idle")
                self._take_upload = first == 1
                if result == "great":
                    self.clips.append(audio)
                    break
                tries += 1
        self._take_upload = False

    async def use_upload(self, audio: np.ndarray) -> bool:
        """A dropped recording: same checks (3 s of speech), then it becomes the whole enrolment. False if it failed."""
        await self.show_state("thinking", "checking")
        result = check_clip(audio, estimate_noise_floor(audio), self.cfg, min_seconds=3.0)
        await self.send("result", n=0, result=result, upload=True)
        await self.show_state("idle")
        if result != "great":
            return False
        self.clips = [audio]
        return True

    async def save(self) -> None:
        """Join the clips and write the voiceprint (the only write). Raises VoiceIdError."""
        await self.send("saving")
        await self.show_state("thinking", "saving")
        parts = [part for clip in self.clips for part in (clip, CLIP_GAP)]
        joined = np.concatenate(parts)
        await asyncio.to_thread(enrol_audio, joined, self.voice_dir, self.verifier)
        self.saved = True
        log.info("Voice enrolment saved")

    async def test(self) -> str:
        """Ask for "Hello ARVEX" and return strong, ok or weak. The test clip is never added to the voiceprint."""
        await self.send("test")
        while True:
            await self.wait_for("record")
            await self.send("recording")
            await self.show_state("listening")
            try:
                heard = await self.assistant.capture(CLIP_WAIT_SECONDS)
            finally:
                await self.show_state("thinking", "checking")
            self._drain()
            if heard is None or speech_seconds(heard.audio) < TEST_MIN_SPEECH_SECONDS:
                await self.send("test", retry=True)  # too short: say it again
                await self.show_state("idle")
                continue
            score = await asyncio.to_thread(score_voice, heard.audio, self.voice_dir, self.verifier)
            return strength(score, self.cfg)

    async def run(self) -> str:
        """The whole screen. Returns the one line ARVEX says at the end."""
        self._warm = asyncio.create_task(asyncio.to_thread(self._warm_model))
        self._warm.add_done_callback(_consume)
        await self.read_lines(SENTENCES, 1, len(SENTENCES))
        total = len(SENTENCES)
        for round_ in range(MAX_TESTS):
            await self.save()
            verdict = await self.test()
            last = round_ + 1 >= MAX_TESTS
            await self.send("verdict", verdict=verdict, **({"final": True} if verdict == "weak" and last else {}))
            await self.show_state("idle")
            if verdict != "weak":
                return SAID_STRONG if verdict == "strong" else SAID_OK
            if last:
                return SAID_WEAK
            await self.wait_for("more")
            total += len(EXTRA_SENTENCES)
            await self.read_lines(EXTRA_SENTENCES, len(SENTENCES) + 1, total)
        return SAID_WEAK

    def _warm_model(self) -> None:
        """Load the speaker model while he reads the first line, so saving doesn't wait for it."""
        self.verifier.embed(np.zeros(SAMPLE_RATE, dtype=np.float32), SAMPLE_RATE)


def _consume(task: asyncio.Task) -> None:
    """A failed warm-up is not an error here: saving reports a model that won't load."""
    with contextlib.suppress(BaseException):
        task.exception()

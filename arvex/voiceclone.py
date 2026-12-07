"""Speaking in Dilshan's own voice: a local clone engine in front of the stock voice chain.

The clone is only for ARVEX's spoken replies to Dilshan on this PC. Anything sent to another
person (calls, SMS, email) must take its voice from `main.outbound_synthesizer`, never from here.
Dilshan's recording is read from `data/voice/` only, and is never logged or sent anywhere.
"""

from __future__ import annotations

import asyncio
import importlib.util
import logging
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

from .tts import Synthesizer, to_wav

# The saved choice and VoiceSelector live in voiceclone_choice.py (#1732); imported back so old imports work.
from .voiceclone_choice import (  # noqa: F401
    ENGINES,
    NO_LOCAL_VOICE,
    NOT_SET_UP,
    SAVED_FILE,
    STARTUP_NOTICE,
    USING_CLONE,
    USING_STOCK,
    WHICH_CLONE,
    WHICH_STOCK,
    VoiceSelector,
    _load_saved,
    load_choice,
    load_preset,
    save_choice,
)

log = logging.getLogger(__name__)

CLONE_TIMEOUT = 3.0  # seconds one sentence may take before the stock voice speaks it instead
RECORDING_SUFFIXES = (".wav",)


class CloneEngine(Protocol):
    def load(self) -> None: ...

    def render(self, text: str) -> tuple[Sequence[float], int]:
        """Samples in -1..1 and their sample rate."""
        ...


def find_recording(voice_dir: Path) -> Path | None:
    """Dilshan's recording: the first WAV file directly in `voice_dir`."""
    try:
        files = sorted(p for p in voice_dir.iterdir() if p.is_file() and p.suffix.lower() in RECORDING_SUFFIXES)
    except OSError:
        return None
    return files[0] if files else None


class CloneSynthesizer:
    """Satisfies `Synthesizer`. Any failure, or empty audio, is spoken by `fallback` instead."""

    def __init__(self, engine: CloneEngine, fallback: Synthesizer, voice_dir: Path,
                 package: str | None = None, timeout: float = CLONE_TIMEOUT,
                 base: float | None = None, per_char: float = 0.0) -> None:
        self.engine = engine
        self.fallback = fallback
        self.voice_dir = voice_dir
        self.package = package  # import name the engine needs; checked without importing it
        self.timeout = timeout  # the most any sentence may take, and the most one waits for its turn
        self.base = timeout if base is None else base
        self.per_char = per_char
        self._loaded = False
        self._broken = False
        self._warned = False
        self._warming: asyncio.Task | None = None
        self._late: asyncio.Future | None = None  # a sentence that took too long, still rendering
        # A thread lock, as in KokoroSynthesizer: a cancelled sentence's thread keeps running.
        self._lock = threading.Lock()

    @property
    def ready(self) -> bool:
        if self._broken or find_recording(self.voice_dir) is None:
            return False
        needs = getattr(self.engine, "needs", None)
        if needs is not None and not all(path.is_file() for path in needs()):
            return False
        if self.package is None:
            return True
        try:
            return importlib.util.find_spec(self.package) is not None
        except (ImportError, ValueError):
            return False

    def _warn_once(self, why: str, exc: BaseException | None = None) -> None:
        if not self._warned:
            self._warned = True
            log.warning("Your cloned voice failed (%s); using my normal voice.", why, exc_info=exc)

    def _load(self) -> None:
        if not self._loaded:
            self.engine.load()
            self._loaded = True

    def _speak(self, text: str, on_start=None) -> bytes:
        with self._lock:
            if on_start is not None:
                on_start()
            self._load()
            samples, rate = self.engine.render(text)
        if len(samples) == 0:
            return b""
        return to_wav(samples, rate)

    def _load_locked(self) -> None:
        with self._lock:
            self._load()

    async def warm_up(self) -> None:
        """Load the model in the background so the first sentence isn't slow."""
        try:
            await asyncio.to_thread(self._load_locked)
        except Exception as exc:
            self._broken = True
            self._warn_once("it didn't load", exc)

    def start_warm_up(self) -> asyncio.Task | None:
        """Start loading in the background, once. Until it is loaded, sentences use `fallback`."""
        if self._loaded or self._broken:
            return None
        if self._warming is None or self._warming.done():
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:  # not inside ARVEX's loop: the first sentence loads it instead
                return None
            self._warming = loop.create_task(self.warm_up())
        return self._warming

    def time_for(self, text: str) -> float:
        """How long `text` may render: about as long as it takes to say, so a reply never stalls (#832)."""
        return min(self.timeout, self.base + len(text) * self.per_char)

    async def synthesize(self, text: str) -> bytes:
        # Loading takes longer than one sentence may, so don't queue sentences behind it.
        if self._broken or (self._warming is not None and not self._warming.done()):
            return await self.fallback.synthesize(text)
        # A sentence that took too long keeps rendering and holds the lock: don't wait behind it (#832).
        if self._late is not None and not self._late.done():
            log.info("Your voice is still busy with a slow sentence; my normal voice speaks this one.")
            return await self.fallback.synthesize(text)
        loop = asyncio.get_running_loop()
        started = asyncio.Event()
        render = asyncio.ensure_future(
            asyncio.to_thread(self._speak, text, lambda: loop.call_soon_threadsafe(started.set)))
        limit = self.time_for(text)
        try:
            # Sentences made ahead wait their turn while earlier ones play; the clock starts when this one does.
            turn = asyncio.ensure_future(started.wait())
            await asyncio.wait({render, turn}, timeout=self.timeout, return_when=asyncio.FIRST_COMPLETED)
            turn.cancel()
            done = {render} if render.done() else set()
            if not done and started.is_set():
                done, _ = await asyncio.wait({render}, timeout=limit)
            if not done:
                self._late = render
                render.add_done_callback(_quiet)
                self._warn_once("it was too slow")
                # Every time, not only the first: the words stay out of the log.
                log.info("Your voice took over %.1f s for a %d-character sentence; my normal voice spoke it.",
                         limit, len(text))
                return await self.fallback.synthesize(text)
            audio = render.result()
        except Exception as exc:
            if not self._loaded:
                self._broken = True  # it didn't load: don't try again on every sentence
            self._warn_once("it errored", exc)
        else:
            if audio:
                return audio
            self._warn_once("it returned no audio")
        return await self.fallback.synthesize(text)


def _quiet(future: asyncio.Future) -> None:
    """A late sentence nobody waits for any more: read its error so asyncio doesn't log it."""
    if not future.cancelled():
        future.exception()

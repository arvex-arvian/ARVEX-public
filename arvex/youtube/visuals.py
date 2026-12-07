"""Make the visuals of a Short: one clip per shot-list line, and `credits.json` for every outside clip.

Every collaborator is passed in (recorder, stock client, redactor, card maker), so tests use fakes and need no
screen, ffmpeg, network or API key. A raw screen clip lives only in `visuals/.raw/` and is deleted in a `finally`:
it reaches `visuals/line-<n>-screen.mp4` only as the output of the redactor.

The face and screen recordings live here; reading the plan (`visuals_plan`), making the other clips
(`visuals_make`) and the credits (`visuals_credits`) were split out (#1767) as mixins of `VisualsMaker`. Every name
that moved is imported back, so `from arvex.youtube.visuals import X` works.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Protocol

from .plan import Overrides, ShortFolder
from .rankcards import RankCards
from .recorder import MAX_SECONDS, RecordError, Region, ScreenRecorder
from .redact import ClipRedactor, RedactionError
from .shotlist import Shot
from .stickman import StickmanScenes
from .stock import StockClient
from .visuals_credits import VisualsCreditsMixin, credit_entry, credits_block  # noqa: F401
from .visuals_make import NO_STOCK_KEY, CardMaker, SceneMaker, VisualsMakeMixin  # noqa: F401
from .visuals_plan import SOURCE_NAMES, Report, VisualsPlanMixin, say_numbers  # noqa: F401

log = logging.getLogger(__name__)

REDACT_TIMEOUT = 90.0  # a clip that takes longer than this to check is dropped
STOP_GRACE = 15.0  # how long ffmpeg gets to finish after the stop signal
WORDS_PER_SECOND = 2.5
FACE_MIN, FACE_MAX = 2.0, 30.0
LEVEL_STEP = 0.1
DROPPED = "I couldn't check that recording for private text, so I didn't keep it."

Say = Callable[[str], Awaitable[object]]


class FaceHub(Protocol):
    """The part of the hub the face demo uses: it owns the message shapes and remembers the state."""

    state: str

    async def set_state(self, state: str, detail: str = "") -> None: ...

    async def send_level(self, level: float) -> None: ...


class VisualsMaker(VisualsPlanMixin, VisualsMakeMixin, VisualsCreditsMixin):
    def __init__(self, folder: ShortFolder, *, recorder: ScreenRecorder, redactor: ClipRedactor, cards: CardMaker,
                 stock: StockClient | None = None, rank_cards: RankCards | None = None,
                 screen_region: Callable[[], Region | None] = lambda: None,
                 face_region: Callable[[], Region | None] = lambda: None, scrub: Callable[[str], str] = lambda s: s,
                 hub: FaceHub | None = None, stickman: SceneMaker | None = None) -> None:
        self.folder = folder
        self.recorder = recorder
        self.redactor = redactor
        self.cards = cards
        self.stock = stock
        self.rank_cards = rank_cards
        self.screen_region = screen_region
        self.face_region = face_region
        self.scrub = scrub
        self.hub = hub
        self.stickman = stickman or StickmanScenes()
        self.overrides = Overrides(folder.visuals / "plan.json")
        self._credits: dict[int, dict] = self._load_credits()
        self._lock = asyncio.Lock()  # one clip at a time: one screen, one ffmpeg

    # --- recording the face and the screen ---------------------------------------------------------------

    async def _face(self, shot: Shot) -> bool:
        region = self.face_region()
        if region is None:
            log.warning("Line %d: the face screen can't be found", shot.n)
            return False
        seconds = min(FACE_MAX, max(FACE_MIN, len(shot.text.split()) / WORDS_PER_SECOND))
        return await self._record(shot.n, "face", region, seconds, asyncio.Event(), face_only=True)

    async def record_line(self, n: int, stop: asyncio.Event, announce: Say | None = None) -> str:
        """Record screen line `n` after saying so out loud. Returns one spoken sentence."""
        shot = self.shot(n)
        if shot is None:
            return f"There's no line {n}."
        if shot.kind != "screen":
            return f"Line {n} isn't a screen line. Say 'use the screen for line {n}' first."
        region = self.screen_region()
        if region is None:
            return "I can't find the screen to record."
        async with self._lock:
            if announce is not None:
                try:
                    await announce("Recording the screen.")  # the line finishes playing before ffmpeg starts
                except Exception:
                    log.warning("Line %d: the warning couldn't be spoken; not recording", n)
                    return "I couldn't say that out loud, so I didn't record."
            self.folder.visuals.mkdir(parents=True, exist_ok=True)
            ok = await self._record(n, "screen", region, MAX_SECONDS, stop)
        return f"Saved line {n}." if ok else DROPPED

    async def _record(self, n: int, kind: str, region: Region, seconds: float, stop: asyncio.Event,
                      face_only: bool = False) -> bool:
        raw_dir = self.folder.raw
        raw_dir.mkdir(parents=True, exist_ok=True)
        raw, cleaned = raw_dir / f"line-{n}-{kind}.mp4", raw_dir / f"line-{n}-{kind}.clean.mp4"
        final = self.folder.clip(n, kind)
        try:
            await self._capture(n, kind, raw, region, seconds, stop)
            await asyncio.wait_for(self.redactor.redact(raw, cleaned, face_only=face_only), REDACT_TIMEOUT)
            if not cleaned.is_file() or cleaned.stat().st_size == 0:
                raise RedactionError("the cleaned clip is empty")
            os.replace(cleaned, final)  # only ever the redactor's output
            return True
        except (RecordError, RedactionError, asyncio.TimeoutError, OSError) as exc:
            log.warning("Line %d: the %s clip was dropped (%s)", n, kind, type(exc).__name__)
            return False
        finally:
            raw.unlink(missing_ok=True)
            cleaned.unlink(missing_ok=True)

    async def _capture(self, n: int, kind: str, raw: Path, region: Region, seconds: float,
                       stop: asyncio.Event) -> None:
        if kind != "face":
            await self.recorder.record(raw, region, stop, seconds)
            return
        recording = asyncio.ensure_future(self.recorder.record(raw, region, stop, seconds + 1))
        try:
            await self._speak_face(seconds)
        finally:
            stop.set()
            try:
                await asyncio.wait_for(recording, STOP_GRACE)  # on a timeout this cancels `recording`
            except asyncio.TimeoutError:
                log.warning("Line %d: the face recording didn't stop in time", n)
        if recording.cancelled() or not raw.is_file():
            raise RecordError("the face recording didn't finish")
        recording.result()

    async def _speak_face(self, seconds: float) -> None:
        """Show the face talking with a made-up level (no sound, no microphone). Only while the face is idle."""
        if self.hub is None or self.hub.state != "idle":
            await asyncio.sleep(seconds)
            return
        try:
            await self.hub.set_state("speaking")
            for i in range(int(seconds / LEVEL_STEP)):
                level = 0.25 + 0.35 * abs(((i * 0.7) % 2) - 1)  # a steady, speech-like wobble
                await self.hub.send_level(level)
                await asyncio.sleep(LEVEL_STEP)
        finally:
            await self.hub.send_level(0.0)
            if self.hub.state == "speaking":  # a wake event during the clip keeps its own state
                await self.hub.set_state("idle")

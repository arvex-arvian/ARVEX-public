"""Redaction of a screen clip before it is saved. Nothing unredacted is ever moved into the visuals folder.

`ClipRedactor` is the interface #745 (picture redaction) replaces. The default, `TextBoxRedactor`, needs a
`TextFinder` (OCR). ARVEX has none yet, so with no finder it fails closed: it raises `RedactionError` and the
caller deletes the raw clip. It draws solid boxes, not a blur, because blurred text can sometimes be read back.
"""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .ffmpeg import ENCODE, Runner, run_ffmpeg

log = logging.getLogger(__name__)

SAMPLE_FPS = 2
PAD_SECONDS = 0.5
BOX_PAD = 6
MAX_BOXES = 150
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+|\w@\w")  # a split email still has its @
FRAMES_TIMEOUT = 60.0


class RedactionError(Exception):
    """The clip could not be checked or cleaned. The caller must not keep it."""


@dataclass(frozen=True)
class Word:
    text: str
    x: int
    y: int
    width: int
    height: int


class TextFinder(Protocol):
    async def find(self, image: Path) -> list[Word]:
        """Every word the OCR reads in the picture, with its box in pixels."""
        ...


class ClipRedactor(Protocol):
    async def redact(self, raw: Path, out: Path, *, face_only: bool = False) -> None:
        """Write a cleaned copy of `raw` to `out`. Raises RedactionError. `face_only` marks the face page,
        which shows no user data."""
        ...


class PrivateTerms:
    """What must never show: data/youtube/private.txt, contact names, anything the vault redactor knows, emails."""

    def __init__(self, private_file: Path | None = None, names: Callable[[], Iterable[str]] = lambda: (),
                 found: Callable[[str], bool] = lambda text: False) -> None:
        self.private_file = private_file
        self._names = names
        self._found = found

    def terms(self) -> list[str]:
        out: set[str] = set()
        if self.private_file is not None:
            try:
                lines = self.private_file.read_text(encoding="utf-8").splitlines()
            except FileNotFoundError:
                lines = []
            except (OSError, UnicodeDecodeError) as exc:
                raise RedactionError("the private list can't be read") from exc
            out.update(line.strip().casefold() for line in lines if line.strip() and not line.startswith("#"))
        for name in self._names():
            out.update(part.casefold() for part in name.split() if len(part) >= 3)
            out.add(name.casefold())
        return sorted(t for t in out if t)

    def matches(self, text: str, terms: list[str]) -> bool:
        folded = text.casefold()
        return bool(EMAIL.search(text)) or any(t in folded for t in terms) or self._found(text)


class TextBoxRedactor:
    def __init__(self, finder: TextFinder | None, terms: PrivateTerms, runner: Runner = run_ffmpeg) -> None:
        self.finder = finder
        self.terms = terms
        self.runner = runner

    async def redact(self, raw: Path, out: Path, *, face_only: bool = False) -> None:
        if face_only:  # the face page shows no user data
            await asyncio.to_thread(shutil.copyfile, raw, out)
            return
        if self.finder is None:
            raise RedactionError("no text finder is installed")
        terms = self.terms.terms()
        with tempfile.TemporaryDirectory(prefix="arvex-frames-") as tmp:
            frames = Path(tmp)
            try:
                await self.runner(["-i", str(raw), "-vf", f"fps={SAMPLE_FPS}", str(frames / "%05d.png")],
                                  FRAMES_TIMEOUT)
            except Exception as exc:
                raise RedactionError("the frames can't be read") from exc
            boxes: list[tuple[Word, float]] = []
            for index, frame in enumerate(sorted(frames.glob("*.png"))):
                try:
                    words = await self.finder.find(frame)
                except Exception as exc:
                    raise RedactionError("the text finder failed") from exc
                boxes.extend((w, index / SAMPLE_FPS) for w in words if self.terms.matches(w.text, terms))
        if not boxes:  # nothing matched: still re-encode so `out` is always a fresh file
            await self._encode(raw, out, "null")
            return
        await self._encode(raw, out, ",".join(self.filters(boxes)))

    async def _encode(self, raw: Path, out: Path, vf: str) -> None:
        try:
            await self.runner(["-i", str(raw), "-vf", vf, *ENCODE, str(out)], FRAMES_TIMEOUT)
        except Exception as exc:
            raise RedactionError("the clip can't be cleaned") from exc

    @staticmethod
    def filters(boxes: list[tuple[Word, float]]) -> list[str]:
        """One solid drawbox per place, on for each sampled moment it was seen (padded either side)."""
        windows: dict[tuple[int, int, int, int], list[list[float]]] = {}
        for word, t in boxes:
            key = (max(0, word.x - BOX_PAD), max(0, word.y - BOX_PAD), word.width + 2 * BOX_PAD,
                   word.height + 2 * BOX_PAD)
            spans = windows.setdefault(key, [])
            start, end = max(0.0, t - PAD_SECONDS), t + PAD_SECONDS + 1 / SAMPLE_FPS
            if spans and start <= spans[-1][1]:
                spans[-1][1] = max(spans[-1][1], end)
            else:
                spans.append([start, end])
        parts = [f"drawbox=x={x}:y={y}:w={w}:h={h}:color=black:t=fill:enable='between(t,{a:g},{b:g})'"
                 for (x, y, w, h), spans in windows.items() for a, b in spans]
        if len(parts) > MAX_BOXES:
            raise RedactionError("too much private text to hide")
        return parts

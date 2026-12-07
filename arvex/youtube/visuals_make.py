"""Making the title, stock and stickman clips of a Short. Split out of `visuals.py` (#1767); `VisualsMaker` gets
these methods from `VisualsMakeMixin`. The face and screen recordings stay in `visuals.py`.
`from arvex.youtube.visuals import X` still works for every name here."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Protocol

from . import ranking
from .edit import script_style
from .ffmpeg import FfmpegError
from .plan import ShortFolder
from .shotlist import Shot
from .stickman import SAID_FAILED, SAID_NO_FFMPEG, NoFfmpeg
from .stock import StockError
from .visuals_credits import credit_entry
from .visuals_plan import Report

log = logging.getLogger("arvex.youtube.visuals")  # the same logger name as before the split

NO_STOCK_KEY = "No stock key, using a title card instead."


class CardMaker(Protocol):
    async def make(self, text: str, out: Path) -> None: ...


class SceneMaker(Protocol):
    async def make(self, folder: ShortFolder) -> list[int]: ...


class VisualsMakeMixin:
    """VisualsMaker methods that make the title, stock and stickman clips."""

    # --- making clips ------------------------------------------------------------------------------------

    async def make_all(self) -> Report:
        """Title, stock and face lines. Screen lines wait until Dilshan asks to record them. A T5 Short (#1105)
        gets one drawn stickman scene per spoken line instead, and no outside clips."""
        async with self._lock:
            if script_style(self.folder)[0] == "T5":
                return await self._stickman()
            shots = self.shots()
            report = Report(total=len(shots))
            if not shots:
                return report
            self.folder.visuals.mkdir(parents=True, exist_ok=True)
            for shot in shots:  # back from T5: a stale scene must not stand in for a clip that fails below
                self.folder.clip(shot.n, "stickman").unlink(missing_ok=True)
            for shot in shots:
                try:
                    ok = await self._make(shot, report)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    log.exception("Line %d: making the clip failed", shot.n)
                    ok = False
                if ok and shot.kind == "stock":
                    self._write_credits({s.n for s in shots})  # a timeout later keeps the clips already made
                if shot.kind == "screen":
                    if self.folder.clip(shot.n, "screen").is_file():
                        report.made.append(shot.n)
                    else:
                        report.needs_screen.append(shot.n)
                elif ok:
                    report.made.append(shot.n)
                else:
                    report.failed.append(shot.n)
            self._write_credits({s.n for s in shots})
            return report

    async def _stickman(self) -> Report:
        self._credits = {}
        self.folder.visuals.mkdir(parents=True, exist_ok=True)
        try:
            made = await self.stickman.make(self.folder)
        except NoFfmpeg:
            return Report(stopped=SAID_NO_FFMPEG)
        except Exception:
            log.exception("The stickman scenes failed")
            lines = [s.n for s in self.shots()]
            return Report(total=len(lines), failed=lines, stopped=SAID_FAILED)
        for n in made:  # a scene replaces any older clip of its line, so the line has one kind
            for kind in ("title", "stock", "character"):
                self.folder.clip(n, kind).unlink(missing_ok=True)
        self._write_credits(set())
        return Report(made=made, total=len(made))

    async def _make(self, shot: Shot, report: Report) -> bool:
        if shot.kind is None:
            log.info("Line %d: %s", shot.n, shot.error)  # spoken as "didn't work", with the reason in the log
            return False
        if shot.kind == "screen":
            return False
        if shot.kind == "face":
            return await self._face(shot)
        if shot.kind == "stock":
            return await self._stock(shot, report)
        return await self._title(shot)

    async def _rank_card(self, shot: Shot) -> bool:
        """A "Top 5" Short (#1104): line 1 gets the title card, each item line its rank-then-reveal card, the last
        line the plain card. False when this isn't such a Short or its lines don't match the ranking."""
        found = await asyncio.to_thread(ranking.load, self.folder.path)
        if self.rank_cards is None or found is None:
            return False
        rank, channel = found
        if len(self.shots()) != len(rank.items) + 2:
            return False
        out = self.folder.clip(shot.n, "title")
        if shot.n == 1:
            await self.rank_cards.title(rank, out, channel)
        elif shot.n <= len(rank.items) + 1:
            await self.rank_cards.item(rank.items[shot.n - 2], out, channel)
        else:
            return False
        return True

    async def _title(self, shot: Shot) -> bool:
        if await self._rank_card(shot):
            self._credits.pop(shot.n, None)
            return True
        await self.cards.make(shot.text or f"Line {shot.n}", self.folder.clip(shot.n, "title"))
        self._credits.pop(shot.n, None)
        return True

    async def _stock(self, shot: Shot, report: Report) -> bool:
        if self.stock is None:
            if NO_STOCK_KEY not in report.notes:
                report.notes.append(NO_STOCK_KEY)
            return await self._title(shot)
        out = self.folder.clip(shot.n, "stock")
        try:
            clip = await self.stock.find(self.scrub(shot.query or shot.text))
            if clip is None:
                log.info("Line %d: no stock clip found; using a title card", shot.n)
                return await self._title(shot)
            await self.stock.fetch(clip, out)
        except (StockError, FfmpegError) as exc:
            log.warning("Line %d: %s; using a title card", shot.n, exc)
            out.unlink(missing_ok=True)
            return await self._title(shot)
        if not out.is_file():
            return await self._title(shot)
        self._credits[shot.n] = credit_entry(shot.n, clip)
        return True

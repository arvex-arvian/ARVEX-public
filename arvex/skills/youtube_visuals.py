"""Visuals for a YouTube Short (#844): "make the visuals for this Short", "use stock for line 3", "record line 2",
and the edit step: "put the Short together" joins the clips, the voiceover and captions into `short.mp4`.

The work lives in `arvex.youtube`. Recording the screen is above SAFE, so the voice lock applies to it, and it
only starts after ARVEX has said "Recording the screen" out loud. Off with ARVEX_YOUTUBE_VISUALS=0.

The commands and spoken report live in `youtube_visuals_words.py` and making, recording and editing in
`youtube_visuals_work.py` (#1752); they are imported back here, so `from arvex.skills.youtube_visuals import X`
still works.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from ..config import PROJECT_ROOT
from ..contacts import ContactBook
from ..monitors import list_monitors, renumber
from ..screens import parse_order, plan_screens
from ..tools import Tier
from ..vault.redact import REDACTOR
from ..youtube.edit import SAID_FAILED, EditError, EditResult, make_short  # noqa: F401
from ..youtube.ffmpeg import FfmpegError  # noqa: F401
from ..youtube.plan import ShortFolder
from ..youtube.rankcards import RankCards
from ..youtube.recorder import GdigrabRecorder, Region
from ..youtube.redact import PrivateTerms, TextBoxRedactor
from ..youtube.stock import PexelsClient
from ..youtube.titlecard import TitleCards
from ..youtube.visuals import Report, VisualsMaker, say_numbers  # noqa: F401
from . import Skill, SkillContext, env_bool, env_int, env_str
from .youtube_visuals_words import (  # noqa: F401
    _ASK,
    _EDIT,
    _FILLER,
    _KIND,
    _MAKE,
    _NUM,
    _RECORD,
    _STOP,
    _USE,
    _WORDS,
    _number,
    _plain,
    spoken_report,
)
from .youtube_visuals_work import ANNOUNCE_TIMEOUT, WORKING_AFTER, YoutubeVisualsWork  # noqa: F401

log = logging.getLogger(__name__)

ROOT = PROJECT_ROOT / "data" / "youtube" / "shorts"
PRIVATE_FILE = PROJECT_ROOT / "data" / "youtube" / "private.txt"


class YoutubeVisualsSkill(YoutubeVisualsWork, Skill):
    name = "youtube_visuals"
    run_timeout = 900.0  # up to 20 lines, each with a search, a download and an encode

    def __init__(self) -> None:
        self.root: Path = ROOT
        self._key = ""
        self._screen = 1
        self._face = "2"
        self._numbers: list[int] = []
        self._stop = asyncio.Event()
        self._recording = False
        self._hub = None
        self._made: dict[Path, VisualsMaker] = {}

    def setup(self, ctx: SkillContext) -> bool:
        if not env_bool("ARVEX_YOUTUBE_VISUALS", True):
            return False
        self._key = env_str("PEXELS_API_KEY", "").strip()
        self._screen = max(1, env_int("ARVEX_YOUTUBE_SCREEN", 1))
        self._face = str(getattr(ctx.settings, "face_screen", "2"))
        self._numbers = parse_order(str(getattr(ctx.settings, "screen_numbers", "") or ""))
        self._hub = ctx.hub
        return True

    def tier_for(self, request) -> Tier:
        return Tier.CONFIRM if request[0] == "record" else Tier.SAFE

    def match(self, text: str):
        t = _plain(text)
        if _MAKE.fullmatch(t):
            return ("make", 0)
        if found := _USE.fullmatch(t):
            kind = found.group(1)
            return ("use", _number(found.group(2)), _KIND.get(kind, kind))
        if found := _ASK.fullmatch(t):
            return ("ask", _number(found.group(1)))
        if found := _RECORD.fullmatch(t):
            return ("record", _number(found.group(1)))
        if _STOP.fullmatch(t):
            return ("stop", 0)
        if _EDIT.fullmatch(t):
            return ("edit", 0)
        return None

    def maker_for(self, folder: ShortFolder) -> VisualsMaker:
        """The real objects for a Short. Tests replace this with fakes."""
        maker = self._made.get(folder.path)
        if maker is None:
            terms = PrivateTerms(PRIVATE_FILE, lambda: _contact_names(), REDACTOR.found)
            maker = self._made[folder.path] = VisualsMaker(
                folder, recorder=GdigrabRecorder(), redactor=TextBoxRedactor(None, terms), cards=TitleCards(),
                rank_cards=RankCards(), stock=PexelsClient(self._key) if self._key else None,
                screen_region=lambda: _screen_region(self._numbers, self._screen),
                face_region=lambda: _face_region(self._numbers, self._face),
                scrub=REDACTOR.scrub, hub=self._hub)
        return maker

    async def run(self, ctx: SkillContext, request) -> str:
        action, n, *rest = request
        if action == "stop":
            if not self._recording:
                return "I'm not recording."
            self._stop.set()
            return "Stopping the recording."
        folder = ShortFolder.latest(self.root)
        if folder is None:
            return "I can't find a Short with a script yet."
        if action == "edit":
            return await self._edit(ctx, folder)
        maker = self.maker_for(folder)
        if action == "ask":
            return maker.describe(n)
        if action == "use":
            return maker.set_source(n, rest[0])
        if action == "record":
            return await self._record(ctx, maker, n)
        return await self._make(ctx, maker)

    # --- making the clips, recording a line and the edit step are in YoutubeVisualsWork (youtube_visuals_work.py) ---

    async def close(self) -> None:
        self._stop.set()  # the recorder ends ffmpeg


def _contact_names() -> list[str]:
    book = ContactBook()
    book.load()
    return book.names()


def _region_of(monitor) -> Region:
    return Region(monitor.x, monitor.y, monitor.width, monitor.height)


def _screen_region(numbers: list[int], number: int) -> Region | None:
    """Screen `number` as Windows Settings numbers it (ARVEX_SCREEN_NUMBERS), like the rest of ARVEX."""
    for monitor in renumber(list_monitors(), numbers):
        if monitor.number == number:
            return _region_of(monitor)
    return None


def _face_region(numbers: list[int], face_screen: str) -> Region | None:
    """Where the face really is: the same plan `build_screens` makes, so "main" and a missing screen agree."""
    face = plan_screens(renumber(list_monitors(), numbers), face_screen).face
    return _region_of(face) if face is not None else None

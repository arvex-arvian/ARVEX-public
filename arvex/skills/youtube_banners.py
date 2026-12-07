"""Channel banners by voice (#1061): "make the channel banners", "show the banners", "use banner B for Byte",
"cancel".

ARVEX draws options A-C for Nova, Byte and Revo from the family photos in `data/private/family/` (git-ignored),
shows them on the local preview page (`/banners`) and sends one text-only push that they're ready. Nothing goes
to YouTube then. "Use banner B for Byte" says what will change and asks; only a clear spoken yes, at the PC, in
Dilshan's voice when voice lock is on, changes the banner, and only on the channel that is signed in
(`youtube/banners.py` checks it before uploading anything). There is no Claude tool, autopilot job or timer for
this: only Dilshan's own words start a change. No call to Claude.

Split (#1751): the spoken text and words live in `_youtube_banners_words.py`, starting the drawing job, the
preview page and notes in `_youtube_banners_jobs.py`. Both are re-exported here.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from time import monotonic as _monotonic

from ..config import PROJECT_ROOT
from ..tools.base import Tier
from ..vault.types import SecretStr
from ..youtube import channels
from ..youtube.analytics import YouTubeError, YouTubeNotConnected
from ..youtube.banners import (
    OPTIONS,
    BannerError,
    BannerOption,
    load_options,
    make_banners,
    set_banner,
)
from ..youtube.signin import FORCE_SSL, UPLOAD, token_source
from ..youtube.upload import Http, aiohttp_http
from . import Question, Skill, SkillContext, strip_fillers
from ._youtube_banners_jobs import BannerJobs, _browser_open, _log_failure, _name
from ._youtube_banners_words import (  # noqa: F401  (the moved text and words, re-exported)
    _BANNERS,
    _CANCEL,
    _CANCEL_ALWAYS,
    _LETTERS,
    _MAKE,
    _SHOW,
    _USE,
    ASK_SECONDS,
    CANCEL_SECONDS,
    SAID_ALREADY_MAKING,
    SAID_ASK,
    SAID_AT_THE_PC,
    SAID_BUSY,
    SAID_CHANGING,
    SAID_DONE,
    SAID_FAILED,
    SAID_MAKE_FAILED,
    SAID_MAKING,
    SAID_NO_ID,
    SAID_NO_OPTION,
    SAID_NO_PHOTOS,
    SAID_NONE_YET,
    SAID_NOT_CONNECTED,
    SAID_NOT_NOW,
    SAID_OPEN_IT,
    SAID_READY,
    SAID_SHOWN,
    SAID_UNKNOWN,
)

log = logging.getLogger(__name__)


class YoutubeBannersSkill(BannerJobs, Skill):
    name = "youtube_banners"
    needs_speaker = True  # a banner change asked for from the phone is turned down

    def __init__(self, root: Path | None = None, http: Http | None = None,
                 token: Callable[[], Awaitable[SecretStr]] | None = None,
                 opener: Callable[[str], None] | None = None,
                 monotonic: Callable[[], float] | None = None) -> None:
        self.root = root or PROJECT_ROOT
        self.http = http or aiohttp_http
        self._token = token or token_source((UPLOAD, FORCE_SSL))  # UPLOAD: the image; FORCE_SSL: the branding
        self.opener = opener if opener is not None else (_browser_open if hasattr(os, "startfile") else None)
        self.monotonic = monotonic or _monotonic
        self._pending: tuple[BannerOption, str, float] | None = None  # option, expected channel id, asked at
        self._dropped_at: float | None = None
        self._question: Question | None = None
        self._ctx: SkillContext | None = None
        self._make_job: asyncio.Task | None = None
        self._set_job: asyncio.Task | None = None

    def tier_for(self, request: object) -> Tier:
        # Voice lock holds all of it for Dilshan's voice (the family photos are private); cancelling is harmless.
        return Tier.SAFE if request == "cancel" else Tier.CONFIRM

    def match(self, text: str) -> object:
        t = strip_fillers(text)
        if _MAKE.fullmatch(t):
            return "make"
        if _SHOW.fullmatch(t):
            return "show"
        if m := _USE.fullmatch(t):
            letter = _LETTERS.get(m["letter"])
            return ("use", letter, m["name"]) if letter else None
        if _CANCEL_ALWAYS.fullmatch(t) or (_CANCEL.fullmatch(t) and self._waiting()):
            return "cancel"
        return None

    async def run(self, ctx: SkillContext, request: object) -> str:
        self._ctx = ctx
        if request == "cancel":
            self._drop()
            return SAID_NOT_NOW
        if request == "make":
            return await self._make()
        if request == "show":
            return await self._show(ctx)
        if isinstance(request, tuple) and request[0] == "use":
            return await self._use(ctx, request[1], request[2])
        return ""

    # ------------------------------------------------------------------ make

    async def _make_all(self, photos: list[Path]) -> None:
        try:
            for channel in channels.CHANNELS:
                await asyncio.to_thread(make_banners, channel, photos, self.root)
        except BannerError as exc:
            await self._notify(SAID_MAKE_FAILED.format(why=str(exc)))
            return
        except OSError as exc:
            log.warning("Banners: a file problem (%s)", type(exc).__name__)
            await self._notify(SAID_MAKE_FAILED.format(why="a file couldn't be read or saved"))
            return
        names = ", ".join(c.name for c in channels.CHANNELS[:-1]) + f" and {channels.CHANNELS[-1].name}"
        await self._notify(SAID_READY.format(n=len(OPTIONS), names=names))  # text only: no image, no file names

    # ------------------------------------------------------------------ pick, confirm, change

    async def _use(self, ctx: SkillContext, letter: str, spoken: str) -> str:
        if getattr(ctx.speaker, "trigger", "") == "remote":
            return SAID_AT_THE_PC
        channel = channels.find(spoken)
        if channel is None:
            return SAID_UNKNOWN
        options = await asyncio.to_thread(load_options, channel, self.root)
        option = options.get(letter)
        if option is None:
            return SAID_NO_OPTION.format(letter=letter, name=channel.name)
        expected = channels.youtube_id(channel)
        if expected is None:
            return SAID_NO_ID.format(name=channel.name, key=channel.id.upper())
        if self.changing():
            return SAID_BUSY
        self._pending = (option, expected, self.monotonic())
        self._dropped_at = None
        self._question = Question("", self._answer)
        return SAID_ASK.format(name=channel.name, letter=letter)

    async def _answer(self, yes: bool) -> str:
        """Starts the change in the background and returns at once: the yes is cut off after 5 s."""
        pending, self._pending = self._pending, None
        if not yes or pending is None:
            self._dropped_at = self.monotonic() if pending is not None else None
            return SAID_NOT_NOW
        option, expected, asked = pending
        if self.monotonic() - asked > ASK_SECONDS:
            return SAID_NOT_NOW
        if self.changing():
            return SAID_BUSY
        self._set_job = asyncio.create_task(self._change(option, expected), name="youtube-banner-set")
        self._set_job.add_done_callback(_log_failure)
        return SAID_CHANGING.format(name=_name(option))

    async def _change(self, option: BannerOption, expected: str) -> None:
        name = _name(option)
        try:
            token = await self._token()
            await set_banner(option, expected, self.http, token, self.root)
        except BannerError as exc:
            line = SAID_FAILED.format(name=name, why=str(exc))
        except YouTubeNotConnected:
            line = SAID_NOT_CONNECTED.format(name=name)
        except YouTubeError:
            line = SAID_FAILED.format(name=name, why="I couldn't reach YouTube")
        except OSError as exc:
            log.warning("Banners: a file problem (%s)", type(exc).__name__)
            line = SAID_FAILED.format(name=name, why="the banner file couldn't be read")
        else:
            line = SAID_DONE.format(name=name, letter=option.letter)
        await self._notify(line)

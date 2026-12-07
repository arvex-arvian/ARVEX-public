"""Upload an approved Short by voice: "upload the Short", "what's ready to upload?".

ARVEX names the Short and when it goes public, then asks; only a clear yes uploads it (`youtube/upload.py`), and
always as private with a publish time. Only a Short Dilshan approved in "review the Short" (#845) can go up, and
only from the PC (not the phone), in Dilshan's voice when voice lock is on, never for a guest voice, and never
from the autopilot on its own: an upload is a final OK that Dilshan gives himself. The upload runs in the
background and a note says when it's up; a stopped upload is finished next time, never sent twice.

The autopilot's Short waits in the final-OK queue (#976) as "upload the new Short". Dilshan's "yes, upload it"
there calls `ok_approved`: the same checks and the same background upload, for that one Short. Before he has
approved it in "review the Short", the yes opens the video instead and the upload is left to "upload the Short".
"Post the Short now", "make the Short public" or "publish it now" is turned down (#1053): ARVEX only uploads
privately, with a time to go public, and only the exact version Dilshan approved. Every upload, by voice or from
the final-OK queue, goes through `upload`, which checks the bytes and the body (`gate`) before it sends anything.
No call to Claude. The sign-in is the one from "connect YouTube" (#840).

The lines and words are in `_youtube_upload_words`, the upload job in `_youtube_upload_send`; their names are
re-exported here.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from time import monotonic as _monotonic

from ..google_oauth import GoogleClient, TokenStore
from ..tools.base import Tier
from ..vault.types import SecretStr
from ..youtube.slots import CHANNEL_NAMES
from ..youtube.upload import (
    DEFAULT_PUBLISH_TIME,
    OK_REF,
    Http,
    NoTimeZone,
    Upload,
    UploadError,
    aiohttp_http,
    next_upload,
)
from . import Question, Skill, SkillContext, env_str
from ._youtube_upload_send import UploadSending
from ._youtube_upload_words import (  # noqa: F401  (re-exported: callers import them from here)
    _FILLER,
    _NOW,
    _PUBLIC,
    _QUEUE,
    _SHORT,
    _UPLOAD,
    ASK_SECONDS,
    SAID_ALREADY,
    SAID_ASK,
    SAID_ASK_CHANNEL,
    SAID_AT_THE_PC,
    SAID_DONE,
    SAID_DONE_CHANNEL,
    SAID_FAILED,
    SAID_GONE,
    SAID_NO_TIME_ZONE,
    SAID_NONE,
    SAID_NOT_CONNECTED,
    SAID_NOT_NOW,
    SAID_NOT_PUBLIC,
    SAID_PICK_FIRST,
    SAID_QUEUE,
    SAID_QUEUE_CHANNEL,
    SAID_REVIEW_FIRST,
    SAID_REVIEW_NEXT,
    SAID_REVO_WAITS,
    SAID_UP_ALREADY,
    SAID_UPLOADING,
    SAID_WHY,
    NotConnected,
    UploadQueue,
    _plain,
    _publish_time,
    spoken_when,
)
from .youtube_visuals import ROOT

log = logging.getLogger(__name__)


class YoutubeUploadSkill(UploadSending, UploadQueue, Skill):
    name = "youtube_upload"
    needs_speaker = True  # an upload asked for from the phone is turned down
    ok_ref = OK_REF  # the final-OK items this skill finishes (#976); a yes for one from the phone is turned down

    def __init__(self, root: Path | None = None, http: Http | None = None,
                 token: Callable[[], object] | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now().astimezone(),
                 monotonic: Callable[[], float] | None = None) -> None:
        self.root = root or ROOT
        self.http = http or aiohttp_http
        self._token = token  # tests: an async callable returning SecretStr, or raising UploadError
        self.clock = clock
        self.monotonic = monotonic or _monotonic
        self.at = DEFAULT_PUBLISH_TIME
        self.client: GoogleClient | None = None
        self.store: TokenStore | None = None
        self._pending: tuple[Upload, float] | None = None
        self._question: Question | None = None
        self._ctx: SkillContext | None = None
        self._job: asyncio.Task | None = None  # the upload runs here, not inside the yes (cut off after 5 s)
        self.startfile: Callable[[str], None] | None = getattr(os, "startfile", None)  # Windows only

    def setup(self, ctx: SkillContext) -> bool:
        self.at = _publish_time(env_str("ARVEX_YOUTUBE_PUBLISH_TIME", ""))
        client_id, secret = env_str("GOOGLE_CLIENT_ID", "").strip(), env_str("GOOGLE_CLIENT_SECRET", "").strip()
        if client_id and secret:
            self.client = GoogleClient(client_id, SecretStr(secret))
        return True

    def tier_for(self, request: str) -> Tier:
        # Voice lock holds an upload for Dilshan's voice; asking what's ready is harmless.
        return Tier.CONFIRM if request == "upload" else Tier.SAFE

    def match(self, text: str) -> str | None:
        if _PUBLIC.fullmatch(_plain(text, keep_now=True)):
            return "go_public"
        t = _plain(text)
        if _UPLOAD.fullmatch(t):
            return "upload"
        if _QUEUE.fullmatch(t):
            return "queue"
        return None

    def take_question(self, busy: bool = False) -> Question | None:
        question, self._question = self._question, None
        return question

    async def run(self, ctx: SkillContext, request: str) -> str:
        if request == "go_public":
            return SAID_NOT_PUBLIC  # nothing is uploaded and nothing is asked
        if request == "upload" and getattr(ctx.speaker, "trigger", "") == "remote":
            return SAID_AT_THE_PC
        self._ctx = ctx
        now = self.clock()
        if request == "queue":
            return await self._queue(now)
        try:
            item = await asyncio.to_thread(next_upload, self.root, now, self.at)
        except NoTimeZone:
            return SAID_NO_TIME_ZONE
        except UploadError as exc:
            return SAID_WHY.format(why=str(exc))
        if item is None:
            return await asyncio.to_thread(self._why_not) or SAID_NONE
        self._pending = (item, self.monotonic())
        self._question = Question("", self._answer)
        title, when = item.title.removesuffix(" #Shorts"), spoken_when(item.publish_at, now)
        if item.channel is None:
            return SAID_ASK.format(title=title, when=when)
        what = "Revo's slot" if item.channel == "revo" else "daily slot"  # another channel's letter: daily (#1850)
        return SAID_ASK_CHANNEL.format(title=title, channel=CHANNEL_NAMES[item.channel], when=when,
                                       slot=f", {what} {item.slot}" if item.slot else "")

    async def _answer(self, yes: bool) -> str:
        """Starts the upload in the background and returns at once: the yes is cut off after 5 s."""
        pending, self._pending = self._pending, None
        if not yes or pending is None:
            return SAID_NOT_NOW
        item, asked = pending
        if self.monotonic() - asked > ASK_SECONDS:
            return SAID_NOT_NOW
        if self.uploading():
            return SAID_ALREADY
        self._job = asyncio.create_task(self._upload_job(item), name="youtube-upload")
        return SAID_UPLOADING

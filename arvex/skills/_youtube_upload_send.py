"""`youtube_upload`'s background upload: the final-OK yes, the sign-in, sending, and the note when it's up."""

from __future__ import annotations

import asyncio
import logging

from ..google_oauth import GoogleUnreachable, OAuthError, SignInExpired, access_token, aiohttp_post
from ..vault.types import SecretStr
from ..youtube.plan import ShortFolder
from ..youtube.review import has_choice
from ..youtube.slots import CHANNEL_NAMES
from ..youtube.upload import (
    NOT_APPROVED,
    OK_REF,
    SCOPE,
    UPLOADED,
    VIDEO,
    NoTimeZone,
    Upload,
    UploadError,
    ready,
    revo_waits,
    upload,
    upload_for,
)
from . import SkillContext
from ._youtube_upload_words import (
    SAID_ALREADY,
    SAID_DONE,
    SAID_DONE_CHANNEL,
    SAID_FAILED,
    SAID_GONE,
    SAID_NO_TIME_ZONE,
    SAID_NOT_CONNECTED,
    SAID_PICK_FIRST,
    SAID_REVIEW_FIRST,
    SAID_REVIEW_NEXT,
    SAID_REVO_WAITS,
    SAID_UP_ALREADY,
    SAID_UPLOADING,
    SAID_WHY,
    NotConnected,
    spoken_when,
)
from .youtube_auth import PRODUCT

log = logging.getLogger("arvex.skills.youtube_upload")  # the skill's own logger, as before the split


class UploadSending:
    """`YoutubeUploadSkill`'s upload job. Every upload goes through `upload`, which checks before it sends."""

    async def ok_approved(self, ctx: SkillContext, ref: str) -> tuple[str, bool]:
        """Dilshan said yes to "upload the new Short" (`ref` is OK_REF + its folder name) in the final-OK queue.
        Starts that Short's upload in the background like "upload the Short", or, before it is reviewed, opens
        the video and leaves the upload to "upload the Short". Returns the line and whether the item is finished;
        not finished (no video yet, another upload running) keeps it waiting for another yes."""
        name = ref.removeprefix(OK_REF)
        folder = ShortFolder(self.root / name)
        if not name or name.startswith(".") or "/" in name or "\\" in name or not folder.path.is_dir():
            return SAID_GONE, True
        why = await asyncio.to_thread(ready, folder)
        if (folder.path / UPLOADED).exists():
            return SAID_UP_ALREADY, True
        if not await asyncio.to_thread(has_choice, folder):
            return SAID_PICK_FIRST, True  # picking, then "review the Short", then "upload the Short"
        if why == NOT_APPROVED:
            return (SAID_REVIEW_FIRST if await self._show(folder) else SAID_REVIEW_NEXT), True
        if why:
            return SAID_WHY.format(why=why), False
        if self.uploading():
            return SAID_ALREADY, False
        if await asyncio.to_thread(revo_waits, folder, self.root):
            return SAID_REVO_WAITS, False
        try:
            item = await asyncio.to_thread(upload_for, folder, self.root, self.clock(), self.at)
        except NoTimeZone:
            return SAID_NO_TIME_ZONE, False
        self._ctx = ctx
        self._job = asyncio.create_task(self._upload_job(item), name="youtube-upload")
        return SAID_UPLOADING, True

    async def _show(self, folder: ShortFolder) -> bool:
        """Open the Short's video in the default player. False when it can't (not Windows, no video)."""
        video = folder.path / VIDEO
        if self.startfile is None or not video.is_file() or video.is_symlink():
            return False
        try:
            await asyncio.get_running_loop().run_in_executor(None, self.startfile, str(video))
        except OSError as exc:
            log.warning("The Short's video didn't open (%s)", type(exc).__name__)
            return False
        return True

    def uploading(self) -> bool:
        return self._job is not None and not self._job.done()

    async def _upload_job(self, item: Upload) -> None:
        line = await self._upload(item)
        notifier = getattr(self._ctx, "notifier", None)
        if notifier is None:
            log.warning("YouTube upload finished but there's no notifier to say so")
            return
        try:
            await notifier.notify(line)
        except Exception as exc:
            log.warning("YouTube upload: the note wasn't sent (%s)", type(exc).__name__)

    async def _upload(self, item: Upload) -> str:
        try:
            token = await self._access_token()
        except NotConnected:
            return SAID_NOT_CONNECTED
        except UploadError as exc:
            return SAID_FAILED.format(why=str(exc))
        try:
            await upload(item, token, self.http, self.root, self.clock())
        except UploadError as exc:
            return SAID_FAILED.format(why=str(exc))
        except OSError as exc:
            log.warning("YouTube upload: a file problem (%s)", type(exc).__name__)
            return SAID_FAILED.format(why="a file couldn't be read or saved")
        when = spoken_when(item.publish_at, self.clock())
        if item.channel is None:
            return SAID_DONE.format(when=when)
        return SAID_DONE_CHANNEL.format(channel=CHANNEL_NAMES[item.channel], when=when)

    async def close(self) -> None:
        # A cancelled upload is safe: uploading.json lets the next "upload the Short" finish the same one.
        job, self._job = self._job, None
        if job is not None and not job.done():
            job.cancel()
            try:
                await job
            except (asyncio.CancelledError, Exception):
                pass

    async def _access_token(self) -> SecretStr:
        if self._token is not None:
            return await self._token()
        if self.client is None:
            raise NotConnected("no Google client")
        if self.store is None:
            from ..google_oauth import KeyringTokenStore

            self.store = KeyringTokenStore()
        try:
            grant = await asyncio.to_thread(self.store.load, PRODUCT)
        except OAuthError:
            raise UploadError("Windows couldn't read the YouTube sign-in") from None
        if grant is None or SCOPE not in grant.scopes:
            raise NotConnected("not connected for uploads")
        try:
            return await access_token(self.client, grant, post=aiohttp_post())
        except SignInExpired:
            raise NotConnected("the sign-in expired") from None
        except GoogleUnreachable:
            raise UploadError("I couldn't reach Google") from None
        except OAuthError:
            raise NotConnected("the sign-in was refused") from None

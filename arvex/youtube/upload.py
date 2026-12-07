"""Step 8 of a Short: upload an approved Short to YouTube, always private with a publish time.

Rules that hold whatever calls this:
- Only a Short in the approved queue (`review.approved_shorts`, #845) whose `short.mp4` is not newer than the
  approval. A video edited after Dilshan approved it needs a fresh review.
- The bytes sent are the bytes Dilshan approved: `upload` hashes what it is about to send, a resumed upload
  too, and refuses unless it matches the SHA-256 kept in `review.json` (#1053).
- The video is the full-quality render (#1492): `ready` compares it with `render.json` from the edit step (size,
  resolution, bitrate, SHA-256), or, for an older Short with no record, needs at least 1080x1920. A squeezed copy
  is refused before any HTTP call; nothing is ever re-encoded to fit a limit.
- `privacyStatus` is always `private`, with `publishAt` set, so YouTube makes it public at that time and never
  at once (a `videos.insert` with no privacy status would publish straight away).
- `containsSyntheticMedia` is always True (the voice is a TTS voice; ARVEX always ticks the AI box), and the
  description says AI helped make it. Not made for kids.
- `gate` checks the last three rules on the body right before the first HTTP call, with real checks (not
  `assert`, which `python -O` drops). This is the only module that talks to YouTube's videos upload endpoint
  (a test holds it to that).
- A Short is uploaded once: `uploaded.json` in its folder, and a line in `shorts/uploaded.jsonl`.

The HTTP calls are passed in (`Http`), so tests need no network, token or channel. The token is only ever in
the Authorization header.

Split (#1766): `upload_model` (names, `Upload`), `upload_text` (title, description, log, channel), `upload_slots`
(when it goes public, #1054) and `upload_session` (the resumable session). Every name that moved is imported back.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from dataclasses import replace
from datetime import datetime, time, timezone
from pathlib import Path

from ..vault.types import SecretStr
from . import render, slots, week  # noqa: F401
from .guide import planned_comment  # noqa: F401
from .plan import ShortFolder
from .review import REVIEW, Review, approved_shorts, cut_blocker, full_video  # noqa: F401
from .upload_model import (  # noqa: F401
    AI_NOTE,
    CATEGORY_EDUCATION,
    DEFAULT_PUBLISH_TIME,
    DESCRIPTION_MAX,
    LEAD_TIME,
    MAX_BYTES,
    NOT_APPROVED,
    NOT_THAT_VIDEO,
    OK_REF,
    SCOPE,
    TITLE_MAX,
    TOO_SOON,
    UPLOADED,
    UPLOADED_LOG,
    UPLOADING,
    VIDEO,
    Http,
    NoTimeZone,
    Upload,
    UploadError,
    _clean,
    _read_json,
)
from .upload_session import _clear, _finish, _mark_started, _resume, _save, _started, aiohttp_http  # noqa: F401
from .upload_slots import last_revo_slot, next_slot, revo_waits, slot_for, taken_days, upload_for  # noqa: F401
from .upload_text import _clean_block, _known, _records, channel_of, title_and_description, video_channels  # noqa: F401
from .visuals import credits_block  # noqa: F401

log = logging.getLogger(__name__)

UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"


def ready(folder: ShortFolder) -> str | None:
    """Why `folder` can't be uploaded, or None when it can."""
    if (folder.path / UPLOADED).exists():
        return "it's already uploaded"
    if blocked := cut_blocker(folder):  # a cut waits for its long video (#1115)
        return blocked
    if not Review(folder).approved():
        return NOT_APPROVED
    video = folder.path / VIDEO
    try:
        st = video.stat()
        approved_at = (folder.path / REVIEW).stat().st_mtime
    except OSError:
        return "the video isn't made yet"
    if st.st_mtime > approved_at:
        return "the video changed after you approved it, so review it again"
    if not 0 < st.st_size <= MAX_BYTES:
        return "the video file is empty or too big"
    return render.check(video)  # the full-quality render, never a squeezed copy (#1492)


def gate(body: dict, now: datetime) -> str | None:
    """Why `body` must not go to YouTube, or None when it may. The one check every upload passes right before
    its first HTTP call: private, a publish time at least LEAD_TIME away, the AI label, not made for kids, and
    the AI note in the description. Short and safe to say aloud."""
    status = body.get("status") if isinstance(body.get("status"), dict) else {}
    snippet = body.get("snippet") if isinstance(body.get("snippet"), dict) else {}
    if status.get("privacyStatus") != "private":
        return "it wouldn't be private"
    try:
        publish_at = datetime.strptime(status["publishAt"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (KeyError, TypeError, ValueError):
        return "it has no time to go public"
    if publish_at - now < LEAD_TIME:
        return TOO_SOON
    if status.get("containsSyntheticMedia") is not True:
        return "the AI label isn't set"
    if status.get("selfDeclaredMadeForKids") is not False:
        return "it isn't marked as not made for kids"
    description = snippet.get("description")
    if not isinstance(description, str) or AI_NOTE not in description:
        return "the description doesn't say AI helped make it"
    return None


def next_upload(root: Path, now: datetime, at: time = DEFAULT_PUBLISH_TIME) -> Upload | None:
    """The oldest approved Short that can go up, with its title and publish time; None when there is none.
    A Revo Short waits while another Revo upload is half done, so its A/B slot follows a finished one."""
    for folder in approved_shorts(root):
        if ready(folder) is None and not revo_waits(folder, root):
            return upload_for(folder, root, now, at)
    return None


async def upload(item: Upload, token: SecretStr, http: Http, root: Path, now: datetime) -> str:
    """Send `item` to YouTube with a resumable upload. Returns the new video id. Checks `ready` again first, so
    nothing changed between the question and the yes, then that the bytes about to go are the approved ones, then
    `gate`. An upload that started before is finished, not redone. `now` is aware."""
    why = await asyncio.to_thread(ready, item.folder)
    if why:
        raise UploadError(why)
    video = item.folder.path / VIDEO
    data = await asyncio.to_thread(video.read_bytes)
    digest = hashlib.sha256(data).hexdigest()
    approved = (await asyncio.to_thread(Review, item.folder)).video
    if not approved or digest != approved:
        raise UploadError(NOT_THAT_VIDEO)
    started = await asyncio.to_thread(_started, item.folder)
    if started is not None and started[2] != digest:  # an earlier session of other bytes is never finished
        log.info("YouTube: the earlier upload was of another version; starting a new one")
        await asyncio.to_thread(_clear, item.folder)
        started = None
    publish_at = started[1] if started else item.publish_at  # a resumed upload keeps its time
    body = replace(item, publish_at=publish_at).body()
    why = gate(body, now)
    if why:
        if started is not None and why == TOO_SOON:
            await asyncio.to_thread(_clear, item.folder)  # the next try starts afresh with a new time
        raise UploadError(why)
    auth = {"Authorization": f"Bearer {token.get_secret_value()}"}
    if started is not None:
        location, publish_at, _, slot = started
        status, answer = await _resume(http, location, auth, data)
        if status in (404, 410):  # the session ran out before the video was finished: start again
            log.info("YouTube: the earlier upload session expired; starting a new one")
            await asyncio.to_thread(_clear, item.folder)
        else:
            return await _finish(replace(item, slot=slot), root, status, answer, publish_at, digest)
    status, headers, _ = await http(
        "POST", f"{UPLOAD_URL}?uploadType=resumable&part=snippet,status",
        {**auth, "Content-Type": "application/json; charset=UTF-8", "X-Upload-Content-Type": "video/mp4",
         "X-Upload-Content-Length": str(len(data))}, body)
    location = {k.lower(): v for k, v in headers.items()}.get("location", "")
    if status != 200 or not location.startswith("https://www.googleapis.com/"):
        raise UploadError(f"YouTube didn't start the upload ({status})")
    await asyncio.to_thread(_mark_started, item.folder, location, publish_at, digest, item.slot)
    status, _, answer = await http("PUT", location, {**auth, "Content-Type": "video/mp4"}, data)
    return await _finish(item, root, status, answer, publish_at, digest)

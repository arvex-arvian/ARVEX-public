"""The upload step's resumable session and saved records (#845), moved out of `upload.py` (#1766).

`uploading.json` holds YouTube's resumable session from before the first byte goes up. If ARVEX stops halfway
(closed, cancelled, the network dropped), the next try asks YouTube how far it got and finishes that same upload,
so a Short is never uploaded twice. The token is only ever in the Authorization header.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path

from .guide import planned_comment
from .plan import ShortFolder
from .upload_model import UPLOADED, UPLOADED_LOG, UPLOADING, Http, Upload, UploadError

log = logging.getLogger("arvex.youtube.upload")  # the same logger name as before the split


async def _resume(http: Http, location: str, auth: dict, data: bytes) -> tuple[int, dict]:
    """Ask YouTube how much of a started upload it has, and send the rest. Returns the final status and answer."""
    total = len(data)
    status, headers, answer = await http("PUT", location, {**auth, "Content-Range": f"bytes */{total}"}, b"")
    if status != 308:  # 200/201: it was finished already; 404/410: gone; anything else is an error
        return status, answer
    got = {k.lower(): v for k, v in headers.items()}.get("range", "")  # "bytes=0-1234", or none yet
    offset = int(got.rsplit("-", 1)[1]) + 1 if got.startswith("bytes=0-") and got[8:].isdigit() else 0
    log.info("YouTube: finishing an earlier upload from byte %d of %d", offset, total)
    status, _, answer = await http(
        "PUT", location,
        {**auth, "Content-Type": "video/mp4", "Content-Range": f"bytes {offset}-{total - 1}/{total}"},
        data[offset:])
    return status, answer


async def _finish(item: Upload, root: Path, status: int, answer, publish_at: datetime, digest: str) -> str:
    video_id = answer.get("id") if isinstance(answer, dict) else None
    if status not in (200, 201) or not isinstance(video_id, str) or not video_id:
        if 400 <= status < 500 and status not in (404, 408, 410, 429):
            await asyncio.to_thread(_clear, item.folder)  # YouTube turned the video down: a new try starts afresh
        raise UploadError(f"YouTube didn't finish the upload ({status})")
    privacy = ((answer.get("status") or {}).get("privacyStatus")) if isinstance(answer, dict) else None
    if privacy not in (None, "private"):
        log.warning("YouTube reports the new Short as %s, not private", privacy)
    comment = await asyncio.to_thread(planned_comment, item.folder)
    record = {"video_id": video_id, "publish_at": publish_at.isoformat(timespec="minutes"),
              "uploaded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "folder": item.folder.path.name,
              "video_sha256": digest,  # the approved bytes that went up
              "channel": item.channel, "slot": item.slot,
              "title": item.title, "description": item.description,  # as sent: the post check (#1101) compares them
              "comment": comment}  # the pinned comment as planned now, with or without the GUIDE line (#1123)
    await asyncio.to_thread(_save, item.folder, root, record)
    log.info("YouTube: uploaded a Short, private until %s", record["publish_at"])
    return video_id


def _started(folder: ShortFolder) -> tuple[str, datetime, str, str | None] | None:
    """The session, publish time, video SHA-256 ("" from before #1053) and Revo slot of an upload that started
    but didn't finish, or None."""
    try:
        data = json.loads((folder.path / UPLOADING).read_text(encoding="utf-8"))
        location, publish_at = data["location"], datetime.fromisoformat(data["publish_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(location, str) or not location.startswith("https://www.googleapis.com/"):
        return None
    digest = data.get("video_sha256")
    slot = data.get("slot")
    return (location, publish_at, digest if isinstance(digest, str) else "", slot if slot in ("A", "B") else None)


def _mark_started(folder: ShortFolder, location: str, publish_at: datetime, digest: str,
                  slot: str | None = None) -> None:
    tmp = folder.path / (UPLOADING + ".tmp")
    tmp.write_text(json.dumps({"location": location, "publish_at": publish_at.isoformat(), "video_sha256": digest,
                               "slot": slot}),
                   encoding="utf-8")
    os.replace(tmp, folder.path / UPLOADING)


def _clear(folder: ShortFolder) -> None:
    (folder.path / UPLOADING).unlink(missing_ok=True)


def _save(folder: ShortFolder, root: Path, record: dict) -> None:
    tmp = folder.path / (UPLOADED + ".tmp")
    tmp.write_text(json.dumps(record, indent=2), encoding="utf-8")
    os.replace(tmp, folder.path / UPLOADED)
    _clear(folder)
    with open(root / UPLOADED_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


async def aiohttp_http(method: str, url: str, headers: dict, body: bytes | dict,
                       timeout: float = 600.0) -> tuple[int, dict, dict]:
    """The production `Http`."""
    import aiohttp

    kwargs = {"json": body} if isinstance(body, dict) else {"data": body}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
            async with session.request(method, url, headers=headers, **kwargs) as resp:
                try:
                    answer = await resp.json(content_type=None)
                except ValueError:
                    answer = {}
                return resp.status, dict(resp.headers), answer if isinstance(answer, dict) else {}
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise UploadError(f"I couldn't reach YouTube ({type(exc).__name__})") from None

"""The post-upload check (#1101): after a Short goes public, compare the live video with what was approved.

Read only. The client (`LiveVideos`) has two GET methods and no write method, so this module can't post, pin,
edit or delete anything on YouTube. The YouTube API can't pin a comment or say whether one is pinned, so the
check can only see that ARVEX's approved question comment is on the video; pinning stays Dilshan's job in Studio.

- What was planned: the title and description saved in `uploaded.json` (older uploads: rebuilt with
  `upload.title_and_description`), the `#tags` in them, the pinned comment saved in `uploaded.json` (with the GUIDE
  line when it was planned, #1123; older uploads: the `question` in `script.json`, a cut: its `Full video:` line).
  A planned item that is missing counts as a failure, never a pass.
- Result per Short in `<folder>/postcheck.json`: `ok` is final; `failed` is checked again for 48 hours so a fix made
  in Studio turns it to `ok`; `unreached` (offline, 5xx, sign-in expired) is tried again next run. A YouTube error
  never wipes a saved `failed`: it stays, with its items and the error as its note.
- Notes and push texts hold channel names, titles and the approved comment only: no token, no URL with a query.

Split (#1766): `postcheck_model` (names, shapes), `postcheck_state` (saved results), `postcheck_said` (what is said
and pushed) and `postcheck_client` (the read-only client). `planned`, `compare` and the check stay here, and every
name that moved is imported back.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

from ..vault.types import SecretStr  # noqa: F401
from . import slots  # noqa: F401
from .analytics import CALL_TIMEOUT, YouTubeError, YouTubeNotConnected, YouTubeUnreachable  # noqa: F401
from .comments import API, _reason, aiohttp_call  # noqa: F401
from .longscript import affiliate_claims
from .plan import ShortFolder
from .postcheck_client import Call, FakeLiveVideos, GoogleLiveVideos, make_client  # noqa: F401
from .postcheck_model import (  # noqa: F401
    _TAG,
    FILE,
    GRACE,
    PHRASES,
    PUSH_MAX,
    SIGN_IN_AGAIN,
    SIGN_IN_FILE,
    WINDOW,
    Item,
    LiveVideos,
    PlanMissing,
    Planned,
    Result,
    _norm,
    _read_json,
    _when,
    log,
)
from .postcheck_said import _reason_of, push_text, spoken, summary_line  # noqa: F401
from .postcheck_state import (  # noqa: F401
    _not_reached,
    _result,
    _save,
    _saved,
    first_sign_in_note_today,
    mark_pushed,
    uploads,
)
from .review import full_video
from .upload import UPLOADED, UploadError, channel_of, title_and_description


def planned(folder: ShortFolder) -> Planned:
    """What `folder` was uploaded as. Raises PlanMissing when `uploaded.json` or the title can't be read."""
    record = _read_json(folder.path / UPLOADED)
    publish_at = _when(record.get("publish_at")) if isinstance(record, dict) else None
    if not isinstance(record, dict) or publish_at is None or not isinstance(record.get("video_id"), str):
        raise PlanMissing("no upload record")
    title, description = record.get("title"), record.get("description")
    if not (isinstance(title, str) and title and isinstance(description, str)):
        try:
            title, description = title_and_description(folder)  # older uploads: the same text, `choose()` is closed
        except UploadError:
            raise PlanMissing("no title") from None
    script = _read_json(folder.path / "script.json")
    question = script.get("question") if isinstance(script, dict) else None
    link = full_video(folder)[0]
    if link:
        question = f"Full video: {link}"  # a cut's planned comment (#1115)
    if isinstance(record.get("comment"), str) and record["comment"].strip():
        question = record["comment"]  # as planned at upload, with the GUIDE line when it had one (#1123)
    tags = tuple(dict.fromkeys(t.casefold() for t in _TAG.findall(f"{title} {description}")))
    return Planned(title, description, tags, question.strip() if isinstance(question, str) and question.strip()
                   else None, publish_at)


def compare(p: Planned, live: dict, comments: list[str]) -> list[Item]:
    """Every check, in one list: pure, no I/O. A missing live field fails its check."""
    snippet = live.get("snippet") if isinstance(live.get("snippet"), dict) else {}
    status = live.get("status") if isinstance(live.get("status"), dict) else {}
    live_title, live_text = str(snippet.get("title") or ""), str(snippet.get("description") or "")
    items = [Item("title", _norm(live_title) == _norm(p.title), "" if _norm(live_title) == _norm(p.title)
                  else "the live title differs")]
    items.append(Item("visibility", status.get("privacyStatus") == "public", f"it is {status.get('privacyStatus')}"))
    went = _when(snippet.get("publishedAt"))
    on_time = went is not None and abs(went - p.publish_at) <= GRACE
    items.append(Item("on_time", on_time, "no publish time" if went is None else "off by more than 15 minutes"))
    items.append(Item("ai_label", status.get("containsSyntheticMedia") is True, "the altered-content label is off"))
    shown = _norm(f"{live_title} {live_text}")
    missing = [t for t in p.hashtags if t not in shown]
    items.append(Item("hashtags", not missing, f"{len(missing)} missing"))
    live_lines = _norm(live_text)
    lines = [_norm(line) for line in p.description.splitlines() if line.strip()]
    gone = [line for line in lines if line not in live_lines]
    items.append(Item("description", not gone, f"{len(gone)} lines missing"))
    extra = [c for c in affiliate_claims([live_text]) if c not in affiliate_claims([p.description])]
    items.append(Item("affiliate", not extra, "affiliate or sponsor text you didn't approve"))
    if p.question is None:
        items.append(Item("question", False, "no approved question to look for"))
    else:
        found = any(_norm(p.question) in _norm(c) for c in comments)
        items.append(Item("question", found, "not on the video"))
    return items


def saved_results(root: Path, now: datetime) -> list[Result]:
    """The last saved result of each recent Short, with no call to YouTube. A Short never checked is `unreached`."""
    out = []
    for folder, record in uploads(root, now):
        try:
            p = planned(folder)
        except PlanMissing:
            p = None
        out.append(_result(folder, p, record, _saved(folder.path)))
    return out


async def check_due(root: Path, client: LiveVideos, now: datetime) -> list[Result]:
    """Check each Short that is due (never checked, failed, or unreached; not one that passed) and save the
    answer. Returns every recent Short's result, checked now or read from its file. After one YouTube error the
    rest get no more calls, since the same sign-in or network is behind them: each is marked unreached, or keeps
    its saved `failed`."""
    results = []
    stopped: str | None = None
    for folder, record in await asyncio.to_thread(uploads, root, now):
        saved = await asyncio.to_thread(_saved, folder.path)
        try:
            p = planned(folder)
        except PlanMissing:
            p = None
        if saved and saved["result"] == "ok":
            results.append(_result(folder, p, record, saved))
            continue
        if p is None:
            fresh = Result(folder.path.name, channel_of(folder), folder.path.name, _when(record.get("publish_at"))
                           or now, "failed", (Item("plan", False, "nothing to compare with"),),
                           pushed=bool(saved and saved.get("pushed")), fresh=True)
        elif stopped is not None:
            fresh = _not_reached(folder, p, record, saved, stopped)
        else:
            try:
                fresh = await _check_one(folder, record, p, client, saved)
            except YouTubeNotConnected:
                stopped = SIGN_IN_AGAIN
            except YouTubeError:
                stopped = "couldn't reach YouTube"
            if stopped is not None:
                fresh = _not_reached(folder, p, record, saved, stopped)
        try:
            await asyncio.to_thread(_save, folder.path, fresh)
        except OSError:
            log.warning("post check: could not save a result")
        results.append(fresh)
    return results


async def _check_one(folder: ShortFolder, record: dict, p: Planned, client: LiveVideos,
                     saved: dict | None) -> Result:
    video_id = str(record["video_id"])
    live = await client.video(video_id)
    pushed = bool(saved and saved.get("pushed"))
    title = p.title.removesuffix(" #Shorts")
    if live is None:
        items = [Item("video", False, "YouTube has no such video")]
    else:
        snippet = live.get("snippet") if isinstance(live.get("snippet"), dict) else {}
        channel_id = str(snippet.get("channelId") or "")
        comments = await client.own_comments(video_id, channel_id) if channel_id else []
        items = compare(p, live, comments)
    ok = all(i.ok for i in items)
    return Result(folder.path.name, channel_of(folder), title, p.publish_at, "ok" if ok else "failed", tuple(items),
                  pushed=pushed, question=p.question, fresh=True)

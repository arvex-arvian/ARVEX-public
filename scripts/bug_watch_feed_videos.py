"""Bug watch feed: the VIDEOS and TREE data (moved out of bug_watch_feed.py in #1772)."""

from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from bug_watch_feed_io import _read_json, _when, write_atomic

YOUTUBE_CHANNELS = {"revo": "UCnErhmAMvstcURQPzDM8YTg", "nova": "UC55wFcjR_bK162ge7bglVTQ",
                    "byte": "UCY3UsYTUYJqBqYfpYM5jatg"}
PUBLIC_EVERY = timedelta(hours=1)
_VIEWS = re.compile(r'<media:statistics views="(\d+)"')
RECENT_KEEP = 60  # uploads listed for the per-day chart


# ---- videos -----------------------------------------------------------------------------------------------------

STEPS = ("idea", "script", "video", "approve", "youtube", "instagram", "tiktok", "pin", "caption", "linkcheck",
         "verify")
UNTRACKED = ("instagram", "tiktok", "pin", "caption", "linkcheck", "verify")  # nothing on the PC records these yet


def short_steps(folder: Path, now: datetime) -> dict:
    """Each pipeline step's state from the files in one Short's folder: done, working, waiting, todo, untracked."""
    script = _read_json(folder / "script.json")
    review = _read_json(folder / "review.json")
    uploaded = _read_json(folder / "uploaded.json")
    video = (folder / "short.mp4").is_file()
    s = {k: {"state": "untracked", "note": "not tracked yet"} for k in UNTRACKED}
    topic = script.get("topic") if isinstance(script, dict) else None
    s["idea"] = {"state": "done", "note": str(topic or folder.name)[:120]}
    s["script"] = ({"state": "done", "note": "script.json written"} if script is not None
                   else {"state": "todo", "note": "no script yet"})
    if video:
        s["video"] = {"state": "done", "note": "short.mp4 made"}
    elif (folder / "storyboard_ok.json").is_file():
        s["video"] = {"state": "waiting", "note": "storyboard OK'd, video not made yet"}
    elif (folder / "storyboard.json").is_file():
        s["video"] = {"state": "waiting", "note": "storyboard waiting for your OK"}
    else:
        s["video"] = {"state": "todo", "note": "no video yet"}
    status = review.get("status") if isinstance(review, dict) else None
    s["approve"] = ({"state": "done", "note": "approved in review"} if status == "approved"
                    else {"state": "waiting", "note": "waiting for your review"} if video
                    else {"state": "todo", "note": "needs the video first"})
    if isinstance(uploaded, dict):
        at = _when(uploaded.get("publish_at"))
        live = at is not None and at <= now
        s["youtube"] = {"state": "done", "note": ("public since " if live else "private until ")
                        + (at.isoformat(timespec="minutes") if at else "?")}
    elif (folder / "uploading.json").is_file():
        s["youtube"] = {"state": "working", "note": "upload started, not finished"}
    else:
        s["youtube"] = {"state": "todo", "note": "not uploaded"}
    return {k: s[k] for k in STEPS}


def latest_short(shorts: Path) -> Path | None:
    try:
        dirs = [p for p in shorts.iterdir() if p.is_dir() and not p.is_symlink()
                and ((p / "script.json").is_file() or (p / "storyboard.json").is_file())]
    except OSError:
        return None
    return max(dirs, key=lambda p: p.name) if dirs else None  # folders are named <date>-<slug>


def fetch_public_channel(channel_id: str) -> list[dict]:
    """One channel's newest videos from YouTube's public feed: no key, no sign-in, up to its last 15."""
    url = f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        text = resp.read().decode("utf-8", "replace")
    return [{"published": at, "views": int(views)} for at, views in
            zip(re.findall(r"<entry>.*?<published>([^<]+)", text, re.S), _VIEWS.findall(text), strict=False)]


def public_videos(cache: Path, now: datetime, fetch=fetch_public_channel) -> dict:
    """The public count per channel, read from YouTube at most once an hour (this feed runs every minute)."""
    saved = _read_json(cache)
    at = _when(saved.get("at")) if isinstance(saved, dict) else None
    if at is not None and now - at < PUBLIC_EVERY:
        return saved.get("channels") or {}
    channels = {}
    for ch_id, yt_id in YOUTUBE_CHANNELS.items():
        try:
            channels[ch_id] = fetch(yt_id)
        except (OSError, ValueError):
            old = saved.get("channels") or {} if isinstance(saved, dict) else {}
            # Try again in 10 minutes, not every minute: a slow read holds up this one-minute feed.
            retry = now - PUBLIC_EVERY + timedelta(minutes=10)
            write_atomic(cache, {"at": retry.isoformat(timespec="seconds"), "channels": old})
            return old
    write_atomic(cache, {"at": now.isoformat(timespec="seconds"), "channels": channels})
    return channels


def read_videos(root: Path, now: datetime, public: dict | None = None) -> dict:
    from arvex.youtube import slots
    from arvex.youtube.channels import CHANNELS

    shorts = root / "data" / "youtube" / "shorts"
    settings = slots.load(shorts)
    uploads = []
    try:
        for line in (shorts / "uploaded.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if isinstance(r, dict):
                uploads.append(r)
    except OSError:
        pass
    insights = _read_json(root / "data" / "youtube" / "insights.json")
    views_by_id = {}
    if isinstance(insights, dict):
        for row in (insights.get("best") or []) + (insights.get("worst") or []):
            if isinstance(row, dict) and row.get("video_id"):
                views_by_id[row["video_id"]] = int(row.get("views") or 0)
    channels = []
    for ch in CHANNELS:
        keys = [f"{ch.id}:A", f"{ch.id}:B"] if ch.ab_slots else [ch.id]
        mine = [u for u in uploads if u.get("channel") == ch.id]
        pubs = [(u, _when(u.get("publish_at"))) for u in mine]
        live = [u for u, at in pubs if at is not None and at <= now]
        ahead = sorted(at for _, at in pubs if at is not None and at > now)
        last = max((u.get("uploaded_at") or "" for u in mine), default="") or None
        known = [views_by_id[u["video_id"]] for u in mine if u.get("video_id") in views_by_id]
        seen = (public or {}).get(ch.id) or []
        # The upload log may live on the other laptop; what YouTube itself shows wins when it shows more.
        use_public = len(seen) > len(live)
        channels.append({"id": ch.id, "name": ch.name, "slots": [settings.slot(k).strftime("%H:%M") for k in keys],
                         "published": len(seen) if use_public else len(live), "scheduled": len(ahead),
                         "next_publish": ahead[0].isoformat(timespec="minutes") if ahead else None,
                         "last_upload": max(v["published"] for v in seen) if use_public else last,
                         "views": sum(v["views"] for v in seen) if use_public else sum(known) if known else None})
    folder = latest_short(shorts)
    latest = None
    if folder is not None:
        script = _read_json(folder / "script.json")
        latest = {"folder": folder.name, "channel": script.get("channel") if isinstance(script, dict) else None,
                  "steps": short_steps(folder, now)}
    stats = None
    if isinstance(insights, dict):
        stats = {"generated": insights.get("generated"), "period": insights.get("period"),
                 "best": [r for r in insights.get("best") or [] if isinstance(r, dict)][:5]}
    recent = [{"channel": u.get("channel"), "publish_at": u.get("publish_at"), "uploaded_at": u.get("uploaded_at")}
              for u in uploads[-RECENT_KEEP:]]
    if not uploads:
        recent = [{"channel": ch_id, "publish_at": v["published"], "uploaded_at": v["published"]}
                  for ch_id, seen in (public or {}).items() for v in seen][-RECENT_KEEP:]
    return {"generated_at": now.isoformat(timespec="seconds"), "shorts_folder": shorts.is_dir(),
            "uploads": len(uploads), "public_feed": bool(public), "channels": channels, "recent": recent,
            "stats": stats, "latest": latest}

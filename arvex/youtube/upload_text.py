"""The upload step's title, description, upload log and channel (#845), moved out of `upload.py` (#1766).

The description says AI helped make the Short, and a Short is uploaded once: `uploaded.json` in its folder, and a
line in `shorts/uploaded.jsonl`.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import slots
from .plan import ShortFolder
from .review import full_video
from .upload_model import AI_NOTE, DESCRIPTION_MAX, TITLE_MAX, UPLOADED_LOG, UploadError, _clean, _read_json
from .visuals import credits_block


def title_and_description(folder: ShortFolder) -> tuple[str, str]:
    script = _read_json(folder.path / "script.json")
    script = script if isinstance(script, dict) else {}
    # The title of the option Dilshan picked (#1052), else the topic as before.
    topic = _clean(script.get("title"), TITLE_MAX - 9) or _clean(script.get("topic"), TITLE_MAX - 9)
    title = f"{topic} #Shorts" if topic else ""
    if not title:
        raise UploadError("the Short has no topic for a title")
    lines = [_clean(script.get("hook"), 300)]
    lines += [_clean(p, 300) for p in script.get("point") or [] if isinstance(p, str)]
    link = full_video(folder)[0]  # a cut from a long video (#1115): the link is the first line, the AI note stays last
    if link:
        lines = [f"Full video: {link}", "", *lines]
    facts = [f for f in script.get("facts") or [] if isinstance(f, dict) and isinstance(f.get("url"), str)]
    if facts:
        lines += ["", "Sources:"] + [f"- {_clean(f.get('claim'), 200)}: {_clean(f['url'], 300)}" for f in facts]
    credits = _read_json(folder.path / "credits.json")
    if isinstance(credits, list) and credits:
        entries = [c for c in credits if isinstance(c, dict) and {"line", "author", "licence", "link"} <= c.keys()]
        lines += ["", credits_block(entries).strip()] if entries else []
    text = _clean_block("\n".join(line for line in lines if line is not None), DESCRIPTION_MAX - len(AI_NOTE) - 2)
    return title, f"{text}\n\n{AI_NOTE}"  # after the cut, so a long description never loses the AI note


def _clean_block(text: str, limit: int) -> str:
    text = text.replace("<", "").replace(">", "")
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _records(root: Path) -> list[dict]:
    """The lines of `uploaded.jsonl`, oldest first; unreadable lines are skipped."""
    try:
        lines = (root / UPLOADED_LOG).read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            out.append(record)
    return out


def video_channels(root: Path) -> dict[str, str]:
    """{YouTube video id: channel id} of the uploaded channel Shorts, from `uploaded.jsonl` (#1123)."""
    return {record["video_id"]: channel for record in _records(root)
            if isinstance(record.get("video_id"), str) and (channel := _known(record.get("channel")))}


def _known(channel: object) -> str | None:
    return channel if isinstance(channel, str) and channel in slots.CHANNEL_NAMES else None


def channel_of(folder: ShortFolder) -> str | None:
    """The Short's channel id from `script.json`, or None for no channel or one ARVEX doesn't run."""
    script = _read_json(folder.path / "script.json")
    return _known(script.get("channel")) if isinstance(script, dict) else None

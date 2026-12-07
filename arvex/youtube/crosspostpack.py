"""What goes in a cross-post pack (#1122): the caption, the pack itself and its `crosspost.md` text.

Moved out of `crosspost.py` (#1769), which re-exports every name here so `from arvex.youtube.crosspost import X`
keeps working. Writing, reading and ticking off packs stays in `crosspost.py`.
"""

from __future__ import annotations

import json
from pathlib import Path

from . import postcheck
from .channels import Channel, by_id
from .character import AI_LABEL_STEPS, AI_LINE
from .plan import ShortFolder
from .review import VIDEO

VERSION = 1
CAPTION_MAX = 2200  # Instagram's limit; TikTok allows more
PHRASE_MAX = 300
QUESTION_MAX = 300
PLATFORMS = {"instagram": "Instagram", "tiktok": "TikTok"}  # id -> the name in AI_LABEL_STEPS and in speech
DEFAULT_QUESTION = "Which tip will you try first?"
CHECKLIST = ("Signed in to the right account: {handle}.", "AI label turned on.", "Caption pasted.", "Post is live.")


def _read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _clean(text: object, limit: int) -> str:
    """One line with no `#` or backticks, at most `limit` characters."""
    text = " ".join(str(text or "").replace("#", "").replace("`", "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def is_live(folder: ShortFolder) -> bool:
    """The saved post-upload check passed, and it saw the video public."""
    saved = postcheck._saved(folder.path)
    if saved is None or saved.get("result") != "ok":
        return False
    items = saved.get("items") if isinstance(saved.get("items"), list) else []
    return any(isinstance(i, dict) and i.get("id") == "visibility" and i.get("ok") is True for i in items)


def caption(script: dict, channel: Channel, title: str) -> str:
    """Search phrase, the 3 hashtags, the AI-character line, a question: one blank line between each. The phrase
    and the question are capped, so the whole caption stays far below CAPTION_MAX."""
    phrase = _clean(script.get("topic"), PHRASE_MAX) or _clean(title, PHRASE_MAX)
    question = _clean(script.get("question"), QUESTION_MAX) or DEFAULT_QUESTION
    parts = [phrase, " ".join(channel.hashtags), f"{channel.name} is an AI character. {AI_LINE}", question]
    return "\n\n".join(parts)


def build(folder: ShortFolder, channel: Channel) -> dict | None:
    """The pack for `folder`, or None when its upload record or title can't be read. No dates, so the same
    Short always gives the same pack."""
    try:
        title = postcheck.planned(folder).title.removesuffix(" #Shorts")
    except postcheck.PlanMissing:
        return None
    script = _read_json(folder.path / "script.json")
    text = caption(script if isinstance(script, dict) else {}, channel, title)
    return {
        "version": VERSION, "channel": channel.id, "title": _clean(title, PHRASE_MAX), "video": VIDEO,
        "caption": text,
        "platforms": {pid: {"account": channel.handle, "posted": False} for pid in PLATFORMS},
        "ai_label": {name: AI_LABEL_STEPS[name] for name in PLATFORMS.values()},
        "checklist": [c.format(handle=channel.handle) for c in CHECKLIST],
    }


def render(pack: dict) -> str:
    channel = by_id(pack["channel"])
    name = channel.name if channel else pack["channel"]
    lines = [f"# Cross-post {name}'s Short: {pack['title']}", "",
             f"Nothing here is posted by ARVEX. Post `{pack['video']}` yourself, with the AI label on.", ""]
    for pid, platform in PLATFORMS.items():
        state = pack["platforms"][pid]
        done = " (posted)" if state.get("posted") else ""
        lines += [f"## {'Instagram Reel' if pid == 'instagram' else platform}{done}",
                  f"**Account:** {state['account']}", "",
                  f"**File:** `{pack['video']}`, the same file YouTube got.", "",
                  "**Caption:**", "", "```", pack["caption"], "```", "",
                  "**Turn on the AI label:**", *[f"{i}. {s}" for i, s in enumerate(pack["ai_label"][platform], 1)],
                  "", "**Before you tick it off:**", *[f"- [ ] {c}" for c in pack["checklist"]], "",
                  f"Then say \"{name}'s Short is on {platform}\".", ""]
    return "\n".join(lines)

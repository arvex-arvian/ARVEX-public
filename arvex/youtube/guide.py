"""The "comment GUIDE" lead funnel (#1123): the line added to a Short's pinned comment, and the comment itself.

A channel with a guide link and the funnel on gets its question, then GUIDE_LINE, as one comment (so the post check
still finds it). With no link, or the funnel off, the comment stays the question alone: ARVEX never promises a
guide that doesn't exist. A cut from a long video keeps its "Full video: <link>" comment as it is.

Pure apart from reading the Short's own `script.json` and its long video's `uploaded.json`. Nothing here posts or
pins anything: Dilshan posts and pins the comment in Studio.
"""

from __future__ import annotations

import json

from .plan import ShortFolder
from .review import full_video
from .slots import ShortsSettings, load

GUIDE_LINE = "Comment GUIDE for the free step-by-step."


def with_guide(question: str, channel: str | None, settings: ShortsSettings) -> str:
    """`question`, then GUIDE_LINE on its own line when `channel` has a guide link and the funnel is on."""
    return f"{question}\n{GUIDE_LINE}" if settings.guide(channel).link else question


def planned_comment(folder: ShortFolder, settings: ShortsSettings | None = None) -> str | None:
    """The comment Dilshan posts and pins on this Short, or None when the script has no question. `settings`
    defaults to the saved Shorts settings next to the Short's folder. Reads files (call it in a thread); never
    raises."""
    if settings is None:
        settings = load(folder.path.parent)
    link = full_video(folder)[0]
    if link:
        return f"Full video: {link}"  # a cut's planned comment (#1115)
    try:
        script = json.loads((folder.path / "script.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    question = script.get("question") if isinstance(script, dict) else None
    if not isinstance(question, str) or not question.strip():
        return None
    channel = script.get("channel") if isinstance(script.get("channel"), str) else None
    return with_guide(question.strip(), channel, settings)

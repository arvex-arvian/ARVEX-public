"""What the Short review (`youtube_review.py`, #845) shows and says: the checklist card rows and the credits line.

Split out of `youtube_review.py` (#1753); `youtube_review` re-exports these names. The leading underscore keeps
skill discovery from loading this module as a skill.
"""

from __future__ import annotations

from ..youtube.plan import ShortFolder
from ..youtube.policy import item
from ..youtube.review import CheckResult, credits

SAID_NO_CREDITS = "No outside clips, so there are no credits."


def card_items(results: list[CheckResult]) -> list[dict]:
    """One row per check: ticked when it passed. A failed or unanswered one shows its note or "waiting"."""
    rows = []
    for r in results:
        question = item(r.item_id).question
        if r.passed is True:
            rows.append({"text": question, "done": True})
        else:
            rows.append({"text": f"{question} ({r.note or ('no' if r.passed is False else 'waiting')})",
                         "done": False})
    return rows


def credits_line(folder: ShortFolder) -> str:
    entries = credits(folder)
    if not entries:
        return SAID_NO_CREDITS
    names = sorted({str(e.get("author") or "unknown") for e in entries})
    who = names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"
    clips = "clip" if len(entries) == 1 else "clips"
    return f"{len(entries)} stock {clips} from Pexels, by {who}. The links are in credits.md."

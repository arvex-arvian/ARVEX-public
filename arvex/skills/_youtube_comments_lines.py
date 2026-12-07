"""The YouTube comments skill's drafts, batch, confirm-gate tool and spoken count lines (split from
youtube_comments.py, #1747)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from ..tools import Tier
from ..tools.base import Tool, ToolContext, ToolResult
from ..youtube import slots
from ..youtube.comments import GUIDE
from ._youtube_comments_words import SAID_NO_GUIDES
from .pc import say_number


@dataclass
class Draft:
    n: int
    parent_id: str
    author: str
    text: str
    sent: bool = False
    read: bool = False  # read aloud to Dilshan; only these can be sent
    guide: str | None = None  # a GUIDE reply (#1123): its channel id
    video_id: str = ""
    viewer: str = ""


@dataclass
class Batch:
    id: str
    drafts: list[Draft] = field(default_factory=list)

    def left(self) -> list[Draft]:
        return [d for d in self.drafts if not d.sent]

    def unread(self) -> list[Draft]:
        return [d for d in self.drafts if not d.read]

    def heard(self) -> list[Draft]:
        """What "send those replies" posts: kept, not yet posted, and read aloud."""
        return [d for d in self.left() if d.read]


class PostRepliesTool(Tool):
    """Only for the confirm gate: never returned from tools(), so Claude can't call it."""

    name = "post_youtube_replies"
    description = "Post the approved YouTube comment replies."
    tier = Tier.CONFIRM
    untrusted = False

    def describe(self, args: dict) -> str | None:
        count = int(args.get("count") or 0)
        return f"Post {say_number(count)} {'reply' if count == 1 else 'replies'} on YouTube"

    async def run(self, args: dict, ctx: ToolContext) -> ToolResult:
        return ToolResult("Not called directly.", ok=False)


def _and(words: list[str]) -> str:
    return words[0] if len(words) == 1 else ", ".join(words[:-1]) + f" and {words[-1]}"


def counts_line(cats: dict[str, int]) -> str:
    total = sum(cats.values())
    held = cats.get("spam", 0) + cats.get("rude", 0)
    noun = "comment" if total == 1 else "comments"
    if held == total:
        both = "it's spam or rude, so I've set it aside" if total == 1 else \
            f"{'both' if total == 2 else 'all'} spam or rude, so I've set them aside"
        return f"{say_number(total).capitalize()} new {noun}, {both}. No replies needed."
    parts = []
    if cats.get("question"):
        q = cats["question"]
        parts.append(f"{say_number(q)} question{'s' if q > 1 else ''}")
    if cats.get("praise"):
        p = cats["praise"]
        parts.append(f"{say_number(p)} kind word{'s' if p > 1 else ''}")
    if cats.get(GUIDE):
        g = cats[GUIDE]
        parts.append(f"{say_number(g)} guide request{'s' if g > 1 else ''}")
    if held:
        parts.append(f"{say_number(held)} I've set aside as spam or rude")
    return f"{say_number(total).capitalize()} new {noun}: {_and(parts)}."


async def _pieces(lines: list[str]) -> AsyncIterator[str]:
    for line in lines:  # one spoken piece per draft, so there is a natural gap between replies
        yield line


def numbers_line(drafts: list[Draft]) -> str:
    names = [say_number(d.n) for d in drafts]
    return ("Reply " if len(names) == 1 else "Replies ") + _and(names)


def guides_line(drafts: list[Draft]) -> str:
    """"3 guide requests: 2 on Nova, 1 on Byte. Say 'send those replies' to post them." (#1123)"""
    if not drafts:
        return SAID_NO_GUIDES
    per = {c: sum(d.guide == c for d in drafts) for c in slots.CHANNEL_NAMES}
    where = ", ".join(f"{n} on {slots.CHANNEL_NAMES[c]}" for c, n in per.items() if n)
    noun = "request" if len(drafts) == 1 else "requests"
    post = "it" if len(drafts) == 1 else "them"
    return f"{len(drafts)} guide {noun}: {where}. Say 'send those replies' to post {post}."

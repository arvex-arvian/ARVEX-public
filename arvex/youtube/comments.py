"""YouTube comments (#849): the client interface, a fake for tests, and the pure sorting and draft checks.

A comment that is just the word GUIDE (#1123) is sorted in code and answered from a fixed template with that
channel's guide link; `check_draft` allows that one link in it and no other.

Nothing here posts on its own. `arvex/skills/youtube_comments.py` posts only after a spoken CONFIRM yes.
The real client (`GoogleComments`) uses the sign-in of #840 with the `youtube.force-ssl` scope; a grant made
before that scope existed makes ARVEX say "sign in again". The only host called is
`www.googleapis.com/youtube/v3/`, and the token is sent only as an `Authorization` header.

The comment type, interface and fake live in `comments_types.py`, the real client in `comments_google.py` and the
local lists in `comments_store.py` (#1768). Every name there is imported back here, so
`from arvex.youtube.comments import X` keeps working.
"""

from __future__ import annotations

import re

from ..vault.types import SecretStr  # noqa: F401
from .analytics import CALL_TIMEOUT, YouTubeError, YouTubeNotConnected, YouTubeUnreachable  # noqa: F401
from .comments_google import Call, GoogleComments, _reason, _when, aiohttp_call, make_client  # noqa: F401
from .comments_store import GUIDE_KEPT, guide_replied, held_ids, hold, remember_guide  # noqa: F401
from .comments_types import API, FETCH, MAX_BATCH, FakeYouTube, YouTubeComment, YouTubeComments  # noqa: F401

CATEGORIES = ("question", "praise", "spam", "rude")
MAX_COMMENT = 500  # characters of a comment sent to Claude
MAX_DRAFT = 200
FALLBACK_REPLY = "Thanks for asking! I'll keep that in mind."
GUIDE = "guide"  # a "comment GUIDE" request (#1123): sorted in code, never by Claude, so not in CATEGORIES
GUIDE_REPLY = "Here you go: {url} Enjoy!"
GUIDE_MAX = 40  # characters: a longer comment that mentions the word is left to Claude

_URL = re.compile(r"(?:https?://|www\.)\S+|\b[\w-]+\.(?:com|net|org|io|ly|me|co|xyz|info|biz|link|site)\b\S*", re.I)
_EMOJI = re.compile("[\U0001F000-\U0001FAFF☀-➿️‍]")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_PHONE = re.compile(r"\+?\d[\d\s().-]{6,}\d")
_DATE = re.compile(r"\b(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday|tomorrow|tonight|next week|"
                   r"january|february|march|april|june|july|august|september|october|november|december|"
                   r"\d{1,2}/\d{1,2}(?:/\d{2,4})?)\b", re.I)
_MONEY = re.compile(r"[$£€₹¥]|\b\d+(?:\.\d+)?\s?(?:dollars|usd|aud|lkr|rupees|bucks)\b", re.I)
_PROMISE = re.compile(r"\b(?:giveaway|promise|free|discount|prize)\b", re.I)
_HANDLE = re.compile(r"(?:^|\s)[@#]\w")
_SENTENCE = re.compile(r"[.!?]+(?:\s|$)")
_GUIDE = re.compile(r"[\W_]*guide[\W_]*", re.I)  # the word, with punctuation and emoji around it


def presort(comment: YouTubeComment) -> str | None:
    """"spam" for a comment that is only links (or empty once links and emoji are gone), or has a link at all.
    "guide" for a comment that is just the word GUIDE (any case, with punctuation or emoji, at most GUIDE_MAX
    characters, #1123).

    None means Claude sorts it. Pure: no I/O.
    """
    text = comment.text or ""
    rest = _EMOJI.sub("", _URL.sub("", text)).strip(" \t\n.,!?:;-")
    if not rest or _URL.search(text):
        return "spam"
    if len(text.strip()) <= GUIDE_MAX and _GUIDE.fullmatch(text.strip()):
        return GUIDE
    return None


def guide_reply(url: str) -> str:
    """The fixed GUIDE reply with the channel's own link: no Claude call."""
    return GUIDE_REPLY.format(url=url)


def check_draft(text: str, guide_url: str | None = None) -> str | None:
    """The draft if it is safe to post as Dilshan, else None: one or two short sentences, no links,
    contact details, dates, money, promises, handles or hashtags. A GUIDE draft passes `guide_url`: that one link,
    as a word of its own, once, is allowed; any other link still fails."""
    draft = " ".join((text or "").split())
    checked = draft
    if guide_url:
        words = draft.split(" ")
        if guide_url not in words:
            return None
        words[words.index(guide_url)] = "link"
        checked = " ".join(words)
    if not draft or len(draft) > MAX_DRAFT or len(_SENTENCE.findall(checked + " ")) > 2:
        return None
    for bad in (_URL, _EMAIL, _PHONE, _DATE, _MONEY, _PROMISE, _HANDLE, _EMOJI):
        if bad.search(checked):
            return None
    return draft


def speakable_name(author: str) -> str | None:
    """The display name to read aloud, or None ("a viewer"): at most three plain words and 20 characters."""
    name = " ".join((author or "").split())
    if not name or len(name) > 20 or len(name.split()) > 3 or re.search(r"[\d@#_/\\:.]", name):
        return None
    return name if re.fullmatch(r"[^\W\d_]+(?:[ '-][^\W\d_]+)*", name) else None

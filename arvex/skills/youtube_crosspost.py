"""Cross-posting live Shorts by hand (#1122): "what needs cross-posting?", "Nova's Short is on TikTok".

ARVEX only gets the Reel and TikTok ready (`youtube/crosspost.py`); posting stays with a person, so "post it to
TikTok" gets a refusal and nothing is sent. What is posted is kept in each Short's `crosspost.json`. No call to
Claude, no network.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

from ..youtube import channels, crosspost
from ..youtube.crosspost import PLATFORMS, Waiting
from . import Skill, SkillContext, strip_fillers
from .youtube_visuals import ROOT

log = logging.getLogger(__name__)

ASK_FOR = timedelta(minutes=2)  # "Which one, sir?" waits this long for a title
LISTED = 5  # titles said in one answer; the rest are counted

SAID_NOTHING = "Nothing to cross-post, sir."
SAID_LIST = "{count} to cross-post: {items}."
SAID_UNKNOWN = "I run Nova, Byte and Revo."
SAID_NONE_FOR = "Nothing of {name}'s is waiting to go {where}, sir."
SAID_WHICH = "Which one, sir? {titles}."
SAID_MARKED = "Ticked off, sir. {name}'s '{title}' is {where}."
SAID_MARKED_ALL = "Ticked off, sir. {name}'s '{title}' is cross-posted."
SAID_LEFT = " {where} is still to do."
SAID_KEPT = "Okay, nothing ticked off."
SAID_SAVE_FAILED = "I couldn't save that, sir, so nothing is ticked off."
SAID_POST_YOURSELF = "I only get the Reel and TikTok ready, sir. Posting them is yours."

_P = r"(?:instagram|insta|reels?|tiktok|tik tok)"
_ASK = re.compile(r"(?:what|which shorts?) (?:still )?needs? (?:to be )?cross ?post(?:ing|ed)?"
                  r"|what s (?:left|waiting) to cross ?post|(?:is there )?anything (?:left )?to cross ?post")
_MARK = re.compile(rf"(?P<channel>\w+)(?: s)? short (?:is|s|went|has gone|got) (?:up )?"
                   rf"(?:on (?P<p1>{_P})(?: and (?:on )?(?P<p2>{_P}))?|(?P<both>cross ?posted))")
_CLIP = r"(?:reel|tiktok|tik tok)"
_REFUSE = re.compile(rf"(?:post|upload|put|share|send) (?:(?:it|this|that|the short|the video|the reel) )?"
                     rf"(?:to|on) {_P}"
                     rf"|(?:post|upload|share) (?:the|my) {_CLIP}s?(?: and (?:the )?{_CLIP})?"
                     r"|cross ?post (?:it|this|the short)")
_NOT_A_CHANNEL = frozenset({"the", "my", "this", "that", "it", "your", "our", "a", "youtube", "last", "latest",
                            "today", "new", "s"})
_CANCEL = frozenset({"cancel", "never mind", "nevermind", "forget it", "neither", "none of them"})
_ORDINALS = {"first": 0, "the first": 0, "second": 1, "the second": 1, "third": 2, "the third": 2}


def _platform(word: str) -> str:
    return "tiktok" if word in ("tiktok", "tik tok") else "instagram"


def _where(platforms: tuple[str, ...]) -> str:
    """("instagram", "tiktok") -> "on Instagram and TikTok"."""
    return "on " + " and ".join(PLATFORMS[p] for p in platforms)


def _name(channel_id: str) -> str:
    channel = channels.by_id(channel_id)
    return channel.name if channel else channel_id


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def _title_pick(said: str, titles: list[str]) -> int | None:
    """The title `said` names: an ordinal, or the one sharing most of its words (at least half). None if unclear."""
    if said.removesuffix(" one") in _ORDINALS:
        return _ORDINALS[said.removesuffix(" one")]
    for prefix in ("the one about ", "the one called ", "the "):
        said = said.removeprefix(prefix)
    heard = _words(said)
    scores = [len(heard & _words(t)) / max(len(_words(t)), 1) for t in titles]
    best = max(scores, default=0.0)
    return scores.index(best) if best >= 0.5 and scores.count(best) == 1 else None


def _list_line(waiting: list[Waiting]) -> str:
    if not waiting:
        return SAID_NOTHING
    named = [f"{w.channel.name}'s '{w.title}'" for w in waiting[:LISTED]]
    if len(waiting) > LISTED:
        named.append(f"{len(waiting) - LISTED} more")
    items = named[0] if len(named) == 1 else ", ".join(named[:-1]) + " and " + named[-1]
    return SAID_LIST.format(count=len(waiting), items=items)


class YoutubeCrosspostSkill(Skill):
    name = "youtube_crosspost"
    guest_ok = False

    def __init__(self, root: Path | None = None, clock: Callable[[], datetime] = datetime.now) -> None:
        self.root = root or ROOT
        self.clock = clock
        # "Which one, sir?": (channel id, platforms, [(folder, title)], when); memory only
        self._ask: tuple[str, tuple[str, ...], list[tuple[Path, str]], datetime] | None = None

    def match(self, text: str) -> tuple | None:
        t = strip_fillers(text)
        if (answer := self._answer(t)) is not None:
            return answer
        if _ASK.fullmatch(t):
            return ("list",)
        if _REFUSE.fullmatch(t):
            return ("refuse",)
        found = _MARK.fullmatch(t.removeprefix("the "))
        if found is None:
            return None
        word = found.group("channel")
        if word in _NOT_A_CHANNEL:
            return None
        channel = channels.find(word)
        if channel is None:
            return ("unknown",)
        if found.group("both"):
            platforms = tuple(PLATFORMS)
        else:
            said = {_platform(found.group("p1")), *([_platform(found.group("p2"))] if found.group("p2") else [])}
            platforms = tuple(p for p in PLATFORMS if p in said)
        return ("mark", channel.id, platforms)

    def _answer(self, t: str) -> tuple | None:
        """("pick", n) or ("cancel",) when `t` answers a pending "Which one, sir?"; else None."""
        if self._ask is None or self.clock() - self._ask[3] > ASK_FOR:
            return None
        if t in _CANCEL:
            return ("cancel",)
        n = _title_pick(t, [title for _, title in self._ask[2]])
        return ("pick", n) if n is not None and n < len(self._ask[2]) else None

    async def run(self, ctx: SkillContext, request: tuple) -> str:
        kind = request[0]
        if kind == "refuse":
            return SAID_POST_YOURSELF
        if kind == "unknown":
            return SAID_UNKNOWN
        if kind == "cancel":
            self._ask = None
            return SAID_KEPT
        if kind == "pick":
            if self._ask is None:
                return SAID_KEPT
            channel_id, platforms, options, _ = self._ask
            self._ask = None
            folder, title = options[request[1]]
            return await self._mark(channel_id, platforms, folder, title)
        waiting = await asyncio.to_thread(crosspost.refresh, self.root, self.clock().astimezone())
        if kind == "list":
            log.info("youtube_crosspost: %d to cross-post", len(waiting))
            return _list_line(waiting)
        _, channel_id, platforms = request
        mine = [w for w in waiting if w.channel.id == channel_id and set(w.left) & set(platforms)]
        if not mine:
            return SAID_NONE_FOR.format(name=_name(channel_id), where=_where(platforms))
        if len(mine) == 1:
            return await self._mark(channel_id, platforms, mine[0].folder, mine[0].title)
        self._ask = (channel_id, platforms, [(w.folder, w.title) for w in mine[:LISTED]], self.clock())
        return SAID_WHICH.format(titles=" or ".join(f"'{w.title}'" for w in mine[:LISTED]))

    async def _mark(self, channel_id: str, platforms: tuple[str, ...], folder: Path, title: str) -> str:
        name = _name(channel_id)
        try:
            left = await asyncio.to_thread(crosspost.mark, folder, platforms)
        except OSError as exc:
            log.warning("youtube_crosspost: could not save (%s)", type(exc).__name__)
            return SAID_SAVE_FAILED
        if left is None:
            return SAID_NONE_FOR.format(name=name, where=_where(platforms))
        log.info("youtube_crosspost: marked %s on %s", channel_id, ", ".join(platforms))
        if not left:
            return SAID_MARKED_ALL.format(name=name, title=title)
        said = SAID_MARKED.format(name=name, title=title, where=_where(platforms))
        return said + SAID_LEFT.format(where=" and ".join(PLATFORMS[p] for p in left))

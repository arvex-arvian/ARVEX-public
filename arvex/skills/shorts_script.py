"""The Shorts skill's `Fact` and `Script`, word counting and small text helpers, moved out of `shorts.py` (#1745);
`shorts.py` imports them back."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlparse

from ..youtube import channels, dialogue
from ..youtube.policy import (
    T6_OPPONENTS,
    RuleBreak,
    content_problems,
    dialogue_problems,
)
from ..youtube.ranking import TEMPLATE as RANKING_TEMPLATE
from ..youtube.ranking import Ranking
from ..youtube.voiceover import Voiceover
from .shorts_patterns import _FILLER
from .shorts_said import (
    SAID_VOICED,
    SAID_VOICED_DIALOGUE,
    SAID_VOICED_LINES_FALLBACK,
    SAID_VOICED_OWN_FALLBACK,
    SAID_VOICED_TAKE,
)


@dataclass
class Fact:
    claim: str
    url: str | None


@dataclass
class Script:
    topic: str
    hook: str
    point: list[str]
    end_line: str
    shots: list[str] = field(default_factory=list)
    facts: list[Fact] = field(default_factory=list)
    speakers: list[str] = field(default_factory=list)  # one per spoken line; empty in scripts before #1025
    template: str | None = None  # style template id ("T3"), set by ARVEX, never by the model
    shot_seconds: list[float] | None = None  # the template's shot length [lo, hi]; None for no hard cuts
    options: dict[str, dict[str, str]] | None = None  # A, B, C: {"hook", "title"} (#1052); None before that
    title: str | None = None  # the picked option's title; set by choosing, never by the model
    channel: str | None = None  # a channel id from arvex/youtube/channels.py (#1042); None for a plain Short
    joke: str = ""  # the one joke line, word for word from point or end_line (#1113); "" when none was asked for
    ranking: Ranking | None = None  # the "Top 5" countdown (#1104), T4 only; items in spoken order, #1 last
    question: str = ""  # the comment to post under it (#1305); "" in older Shorts or when none passed the checks

    @property
    def is_dialogue(self) -> bool:
        return self.template == dialogue.TEMPLATE

    def spoken(self) -> list[str]:
        return [self.hook, *self.point, self.end_line]

    def words(self) -> int:
        return sum(count_words(line) for line in self.spoken())

    def sourced(self) -> list[Fact]:
        return [f for f in self.facts if f.url]

    def unsourced(self) -> list[Fact]:
        return [f for f in self.facts if not f.url]

    def to_json(self) -> dict:
        data: dict = {"topic": self.topic, "hook": self.hook, "point": self.point, "end_line": self.end_line,
                      "shots": self.shots, "facts": [{"claim": f.claim, "url": f.url} for f in self.facts],
                      "speakers": self.speakers, "template": self.template, "shot_seconds": self.shot_seconds,
                      "options": self.options, "title": self.title}
        if self.channel:
            data["channel"] = self.channel
        if self.joke:
            data["joke"] = self.joke
        if self.is_dialogue:
            data["lines"] = dialogue.mirror(data)  # for people to read: code reads hook, point and end_line
        if self.ranking:
            data["ranking"] = self.ranking.to_json()
        if self.question:
            data["question"] = self.question  # postcheck.planned() looks for this on the live video
        return data

    def for_model(self) -> dict:
        """The draft as the model sees it: no channel, template id, shot length or title, which only ARVEX sets.
        A T6 dialogue is shown as `lines`, the shape it is asked to reply in."""
        data = self.to_json()
        del data["template"], data["shot_seconds"], data["title"]
        data.pop("channel", None)
        if self.is_dialogue:
            for key in ("hook", "point", "end_line", "speakers"):
                del data[key]
        return data

    def opponent(self) -> str:
        """A T6 dialogue's made-up role (Hacker, Customer), fixed by its channel; "" for any other Short."""
        return dialogue.OPPONENTS.get(self.channel or "", "") if self.is_dialogue else ""

    def rule_breaks(self, banned: list[str]) -> list[RuleBreak]:
        texts = [*self.spoken(), *self.shots, *(self.ranking.texts() if self.ranking else [])]
        extra = T6_OPPONENTS if self.is_dialogue else ()
        found = content_problems(texts, self.speakers, banned, extra, real_names=self.template == RANKING_TEMPLATE)
        if self.is_dialogue:
            channel = channels.by_id(self.channel)
            main = channel.name if channel else (self.speakers[0] if self.speakers else "")
            found += dialogue_problems(self.speakers, len(self.spoken()), main, self.opponent())
        return found


def count_words(text: str) -> int:
    return sum(1 for token in text.split() if re.search(r"\w", token))


def voiced_line(made: Voiceover) -> str:
    """What ARVEX says after a voiceover: one take, a fallback (and which), or the own-voice order (#1054)."""
    seconds = round(made.seconds)
    if len(made.speakers) == 2:  # a two-voice dialogue (#1108): the character, then its opponent role
        name, role = made.speakers
        return SAID_VOICED_DIALOGUE.format(seconds=seconds, name=name, opponent=role.lower())
    if made.take == "ok":
        return SAID_VOICED_TAKE.format(seconds=seconds)
    if made.take == "failed":
        said = SAID_VOICED_OWN_FALLBACK if made.voice == "own" else SAID_VOICED_LINES_FALLBACK
        return said.format(seconds=seconds)
    return SAID_VOICED.format(seconds=seconds)


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


def _good_url(url: object) -> str | None:
    if not isinstance(url, str):
        return None
    url = url.strip()
    if not url or re.search(r"\s", url):
        return None
    parts = urlparse(url)
    return url if parts.scheme in ("http", "https") and parts.netloc else None

"""The AI character's script (#933), moved out of `character.py` (#1766): its shape and reading Claude's reply.

A script is spoken as hook + point + the profile's end line, which code adds, like "Made with AI tools." at the end
of every caption: Claude never writes either. Text from Claude is data, never used as a path or a command.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from urllib.parse import urlparse

from .character_profile import Profile


@dataclass
class Fact:
    claim: str
    url: str | None


@dataclass
class CharacterScript:
    topic: str
    hook: str
    point: list[str]
    end_line: str  # the profile's, added by code
    poses: list[str] = field(default_factory=list)  # one per spoken line, end line included
    headlines: list[str] = field(default_factory=list)
    facts: list[Fact] = field(default_factory=list)
    title: str = ""
    caption: str = ""
    question: str = ""  # the comment to post under it (#1305); "" when none passed the checks

    def spoken(self) -> list[str]:
        return [self.hook, *self.point, self.end_line]

    def words(self) -> int:
        return sum(count_words(line) for line in self.spoken())

    def to_json(self) -> dict:
        """`script.json`: the `hook`/`point`/`end_line` shape the edit step reads, plus the character's parts."""
        data = {"topic": self.topic, "hook": self.hook, "point": self.point, "end_line": self.end_line,
                "poses": self.poses, "headlines": self.headlines,
                "facts": [{"claim": f.claim, "url": f.url} for f in self.facts],
                "title": self.title, "caption": self.caption}
        if self.question:
            data["question"] = self.question  # postcheck.planned() looks for this on the live video
        return data

    def draft_json(self) -> dict:
        """What Claude sees in a fix pass: its own keys only (no end line, no end pose)."""
        data = self.to_json()
        del data["end_line"]
        data["poses"], data["headlines"] = self.poses[:-1], self.headlines[:-1]
        return data


def count_words(text: str) -> int:
    return sum(1 for token in text.split() if re.search(r"\w", token))


def _json_object(text: str) -> dict:
    body = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", text.strip()).strip()
    try:
        data = json.loads(body)
    except ValueError:
        start, end = body.find("{"), body.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("not JSON") from None
        try:
            data = json.loads(body[start:end + 1])
        except ValueError:
            raise ValueError("not JSON") from None
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def _strings(data: dict, key: str) -> list[str]:
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ValueError(f"{key} must be a list of text")
    return [" ".join(v.split()) for v in value]


def parse_script(text: str, profile: Profile) -> CharacterScript:
    """The script in Claude's JSON reply, with the end line and end pose added. ValueError if it isn't the
    agreed shape. A pose not in the profile becomes the default pose; missing headlines are left blank."""
    data = _json_object(text)
    hook, topic = data.get("hook"), data.get("topic")
    if not isinstance(hook, str) or not isinstance(topic, str):
        raise ValueError("topic and hook must be text")
    point = [p for p in _strings(data, "point") if p]
    allowed = {p.lower(): p for p in profile.poses}
    lines = 1 + len(point)
    poses = [allowed.get(p.lower(), profile.default_pose) for p in _strings(data, "poses")[:lines]]
    poses += [profile.default_pose] * (lines - len(poses))
    headlines = _strings(data, "headlines")[:lines]
    headlines += [""] * (lines - len(headlines))
    facts: list[Fact] = []
    raw = data.get("facts", [])
    if not isinstance(raw, list):
        raise ValueError("facts must be a list")
    for item in raw:
        if isinstance(item, dict) and isinstance(item.get("claim"), str) and item["claim"].strip():
            url = item.get("url")
            facts.append(Fact(item["claim"].strip(), url.strip() if isinstance(url, str) and url.strip() else None))
    title, caption, question = data.get("title", ""), data.get("caption", ""), data.get("question", "")
    return CharacterScript(" ".join(topic.split()), " ".join(hook.split()), point, profile.end_line,
                           [*poses, profile.end_pose], [*headlines, profile.format], facts,
                           " ".join(title.split()) if isinstance(title, str) else "",
                           " ".join(caption.split()) if isinstance(caption, str) else "",
                           " ".join(question.split()) if isinstance(question, str) else "")


def on_allowed_site(url: str | None, domains: Sequence[str]) -> bool:
    """An https link on one of the profile's source sites (or a page under one)."""
    if not url or re.search(r"\s", url):
        return False
    parts = urlparse(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host == d or host.endswith("." + d) for d in domains)

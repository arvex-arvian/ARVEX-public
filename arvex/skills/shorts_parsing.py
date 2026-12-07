"""The Shorts skill's reply parsing, cleaning and problem checks, moved out of `shorts.py` (#1745); `shorts.py`
imports them back."""

from __future__ import annotations

import json
import re

from ..youtube import channels, styles
from ..youtube.policy import RuleBreak, content_problems
from ..youtube.ranking import TEMPLATE as RANKING_TEMPLATE
from ..youtube.ranking import parse_ranking, ranking_problems
from ..youtube.review import OPTION_TITLE_MAX, options_of
from .shorts_patterns import _JARVIS
from .shorts_said import HOOK_MAX, WORDS_MAX, WORDS_MIN
from .shorts_script import Fact, Script, _good_url, count_words


def reply_json(text: str) -> dict:
    """The JSON object in a model reply (code fences allowed). ValueError if there is none."""
    body = text.strip()
    body = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", body).strip()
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


def _from_lines(raw: object) -> dict:
    """hook, point, end_line and speakers from a T6 reply's `lines`: [{speaker, text}, ...]. ValueError if
    it isn't at least two of those."""
    if not isinstance(raw, list) or len(raw) < 2 or not all(
            isinstance(i, dict) and isinstance(i.get("speaker"), str) and isinstance(i.get("text"), str)
            for i in raw):
        raise ValueError("lines must be a list of at least two {speaker, text}")
    return {"hook": raw[0]["text"], "point": [i["text"] for i in raw[1:-1]], "end_line": raw[-1]["text"],
            "speakers": [i["speaker"] for i in raw]}


def parse_reply(text: str, topic: str) -> Script:
    """The Script in a JSON reply (code fences allowed). ValueError if it is not JSON or not the right shape.
    A T6 reply gives `lines`; a saved `script.json` has hook, point and end_line too, and those win: its `lines`
    is only a mirror."""
    data = reply_json(text)
    if "hook" not in data and "lines" in data:
        data = {**data, **_from_lines(data["lines"])}
    hook, end_line, point = data.get("hook"), data.get("end_line"), data.get("point")
    if not isinstance(hook, str) or not isinstance(end_line, str):
        raise ValueError("hook and end_line must be text")
    if not isinstance(point, list) or not all(isinstance(p, str) for p in point):
        raise ValueError("point must be a list of text")
    shots = data.get("shots", [])
    if not isinstance(shots, list) or not all(isinstance(s, str) for s in shots):
        raise ValueError("shots must be a list of text")
    facts: list[Fact] = []
    raw_facts = data.get("facts", [])
    if not isinstance(raw_facts, list):
        raise ValueError("facts must be a list")
    for item in raw_facts:
        if isinstance(item, dict) and isinstance(item.get("claim"), str):
            facts.append(Fact(item["claim"].strip(), item.get("url") if isinstance(item.get("url"), str) else None))
        elif isinstance(item, str):
            facts.append(Fact(item.strip(), None))
    raw_speakers = data.get("speakers")
    speakers = [s.strip() if isinstance(s, str) else "" for s in raw_speakers] if isinstance(raw_speakers, list) else []
    template, pace = styles.saved_style(data)
    channel = data.get("channel") if channels.by_id(data.get("channel")) else None
    title = data.get("title") if isinstance(data.get("title"), str) else None
    question = " ".join(data["question"].split()) if isinstance(data.get("question"), str) else ""
    return Script(topic, hook.strip(), [p.strip() for p in point if p.strip()], end_line.strip(),
                  [s.strip() for s in shots], [f for f in facts if f.claim], speakers, template, pace,
                  _options(data.get("options")), title, channel,
                  data["joke"].strip() if isinstance(data.get("joke"), str) else "", parse_ranking(data.get("ranking")),
                  question)


def _options(raw: object) -> dict[str, dict[str, str]] | None:
    """The options as given, text only; `option_problems` judges whether they are whole."""
    if not isinstance(raw, dict):
        return None
    found = {}
    for key, value in raw.items():
        if isinstance(key, str) and isinstance(value, dict):
            found[key.strip().upper()] = {k: value[k].strip() if isinstance(value.get(k), str) else ""
                                          for k in ("hook", "title")}
    return found or None


def clean(script: Script) -> Script:
    """"Jarvis" (any case, even inside a word) becomes "ARVEX"; a URL that is not http(s) becomes None."""
    def fix(s: str) -> str:
        return _JARVIS.sub("ARVEX", s)

    options = {k: {"hook": fix(o["hook"]), "title": fix(o["title"])} for k, o in script.options.items()} \
        if script.options else None
    return Script(fix(script.topic), fix(script.hook), [fix(p) for p in script.point], fix(script.end_line),
                  [fix(s) for s in script.shots], [Fact(fix(f.claim), _good_url(f.url)) for f in script.facts],
                  [fix(s) for s in script.speakers], script.template, script.shot_seconds, options,
                  fix(script.title) if script.title else script.title, script.channel, fix(script.joke),
                  script.ranking.map_text(fix) if script.ranking else None, fix(script.question))


def problems(script: Script, lo: int = WORDS_MIN, hi: int = WORDS_MAX, hook_max: int = HOOK_MAX,
             banned: list[str] | None = None) -> list[str]:
    """What is wrong with the shape, and any broken channel rule (#1025). Unsourced facts are left out: asking
    for a fix invites made-up URLs."""
    found: list[str] = []
    if not script.hook:
        found.append("there is no hook")
    elif count_words(script.hook) > hook_max:
        found.append(f"the hook is {count_words(script.hook)} words, need {hook_max} or fewer")
    if not script.point:
        found.append("there is no point")
    if not script.end_line:
        found.append("there is no end line")
    words = script.words()
    if not lo <= words <= hi:
        found.append(f"{words} spoken words, need {lo} to {hi}")
    if len(script.shots) != len(script.spoken()):
        found.append(f"{len(script.shots)} shots for {len(script.spoken())} spoken lines, need one each")
    if script.speakers and len(script.speakers) != len(script.spoken()):
        found.append(f"{len(script.speakers)} speakers for {len(script.spoken())} spoken lines, need one each")
    found += [f"it breaks a channel rule, {r}" for r in script.rule_breaks(banned or [])]
    found += ranking_faults(script)
    return found


def ranking_faults(script: Script) -> list[str]:
    """What is wrong with a T4 script's ranking (#1104); empty for any other template. After the one fix pass any of
    these means nothing is saved. Rule breaks in the ranking text are in `rule_breaks`."""
    if script.template != RANKING_TEMPLATE:
        return []
    if script.ranking is None:
        return ["there is no ranking object with title, keywords and 5 to 7 items"]
    return ranking_problems(script.ranking, script.point)


def ranking_breaks(script: Script, banned: list[str]) -> list[RuleBreak]:
    """Channel rules broken by the ranking's own words (names, reasons, title): fatal for a T4 Short."""
    if script.ranking is None:
        return []
    return content_problems(script.ranking.texts(), [], banned, real_names=True)


def option_problems(script: Script, hook_max: int = HOOK_MAX, banned: list[str] | None = None) -> list[str]:
    """What is wrong with the options A to C (#1052). Any of these after the fix pass means nothing is saved."""
    options = options_of({"options": script.options})
    if options is None:
        return [f"options must be exactly A, B and C, each with a hook and a title of 1 to {OPTION_TITLE_MAX} "
                "characters"]
    found: list[str] = []
    for letter, option in options.items():
        if count_words(option["hook"]) > hook_max:
            found.append(f"option {letter}'s hook is {count_words(option['hook'])} words, need {hook_max} or fewer")
        found += [f"option {letter} breaks a channel rule, {r}"
                  for r in content_problems([option["hook"], option["title"]], [], banned or [])]
    return found

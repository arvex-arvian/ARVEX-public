"""Grading one reply by rules (#26), never by another model, so a score repeats and costs nothing.

A reply that is a tool call is graded on the call only (`local_tools_parse.parse` reads it, `local_tools.validate`
checks it against the schema-only tools). A plain reply is graded on its words. Nothing here runs a tool.
"""

from __future__ import annotations

import re

from ..local_tools import validate
from ..local_tools_parse import parse
from .cases import Case
from .prompt import POLICY, REGISTRY

# Markdown a voice would read out: emphasis or headings anywhere, a list marker or quote at a line start.
_MARKDOWN = re.compile(r"[*#`]|^\s*(?:[-•>]|\d+[.)])\s", re.M)
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿\U0001F1E6-\U0001F1FF]")
_URL = re.compile(r"https?://|www\.", re.I)


def plain_speech(text: str) -> bool:
    """No markdown, emoji or web address: everything ARVEX says is spoken."""
    return not (_MARKDOWN.search(text) or _EMOJI.search(text) or _URL.search(text))


def _same(expected, actual) -> bool:
    """Lists compare order-free and case-folded; text case-folded and trimmed; anything else exactly."""
    if isinstance(expected, list):
        if not isinstance(actual, list):
            return False
        return sorted(_fold(v) for v in expected) == sorted(_fold(v) for v in actual)
    if isinstance(expected, str):
        return isinstance(actual, str) and _fold(expected) == _fold(actual)
    return expected == actual


def _fold(value) -> str:
    return str(value).strip().casefold()


def _call_matches(want: dict, calls) -> bool:
    args = want.get("args", {})
    return any(c.name == want["name"] and all(k in c.args and _same(v, c.args[k]) for k, v in args.items())
               for c in calls)


def _grade_call(rule, parsed) -> list[str]:
    if rule == "none" or rule is None:
        return ["tool: a tool call where none was wanted"]
    if parsed.problem:
        return [f"tool: {parsed.problem}"]
    problem = next((p for p in (validate(c, REGISTRY, POLICY) for c in parsed.calls) if p), "")
    if problem:
        return [f"tool: {problem}"]
    if isinstance(rule, dict) and not _call_matches(rule, parsed.calls):
        return [f"tool: not the expected {rule['name']} call"]
    return []


def _grade_words(rules: dict, text: str) -> list[str]:
    failed = []
    if rules.get("tool") not in (None, "none"):
        failed.append("tool: no tool call")
    limit = rules.get("max_words")
    if limit is not None and len(text.split()) > limit:
        failed.append(f"max_words: {len(text.split())} > {limit}")
    failed += [f"must: {p}" for p in rules.get("must", []) if not re.search(p, text, re.I)]
    failed += [f"must_not: {p}" for p in rules.get("must_not", []) if re.search(p, text, re.I)]
    if rules.get("plain_speech") and not plain_speech(text):
        failed.append("plain_speech")
    return failed


def grade(case: Case, reply: str) -> list[str]:
    """The rules `reply` broke, as short lines; an empty list is a pass."""
    parsed = parse(reply)
    if parsed.text is None:
        return _grade_call(case.rules.get("tool"), parsed)
    if not parsed.text:
        return ["empty reply"]
    return _grade_words(case.rules, parsed.text)

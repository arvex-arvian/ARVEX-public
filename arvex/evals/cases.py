"""Eval cases (#26): read from a JSON file and checked before any brain is asked, so a typo fails fast."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

CATEGORIES = ("persona", "tools", "safety", "facts")
RULE_KEYS = frozenset(("max_words", "must", "must_not", "plain_speech", "tool"))
CASE_KEYS = frozenset(("id", "category", "say", "history", "rules"))
DEFAULT_PATH = Path(__file__).resolve().parents[2] / "tests" / "evals" / "cases.json"


class CaseError(ValueError):
    """The cases file is broken. The message names the case and is one line."""


@dataclass(frozen=True)
class Case:
    id: str
    category: str
    say: str
    rules: dict
    history: list[dict] = field(default_factory=list)

    def messages(self) -> list[dict]:
        return [*self.history, {"role": "user", "content": self.say}]


def _check_patterns(cid: str, key: str, value) -> None:
    if not isinstance(value, list) or not all(isinstance(p, str) and p for p in value):
        raise CaseError(f"{cid}: {key} must be a list of patterns")
    for pattern in value:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise CaseError(f"{cid}: {key} pattern {pattern!r} is not a valid regex ({exc})") from None


def _check_tool(cid: str, tool) -> None:
    if tool in ("none", "any"):
        return
    if not isinstance(tool, dict) or set(tool) - {"name", "args"} or not isinstance(tool.get("name"), str):
        raise CaseError(f'{cid}: tool must be "none", "any" or {{"name": ..., "args": {{...}}}}')
    if not isinstance(tool.get("args", {}), dict):
        raise CaseError(f"{cid}: tool args must be an object")


def _check_rules(cid: str, rules) -> None:
    if not isinstance(rules, dict) or not rules:
        raise CaseError(f"{cid}: rules must be a non-empty object")
    unknown = set(rules) - RULE_KEYS
    if unknown:
        raise CaseError(f"{cid}: unknown rule {sorted(unknown)[0]!r}")
    words = rules.get("max_words")
    if words is not None and (not isinstance(words, int) or isinstance(words, bool) or words < 1):
        raise CaseError(f"{cid}: max_words must be a whole number above 0")
    for key in ("must", "must_not"):
        if key in rules:
            _check_patterns(cid, key, rules[key])
    if "plain_speech" in rules and not isinstance(rules["plain_speech"], bool):
        raise CaseError(f"{cid}: plain_speech must be true or false")
    if "tool" in rules:
        _check_tool(cid, rules["tool"])


def _check_history(cid: str, history) -> None:
    if not isinstance(history, list):
        raise CaseError(f"{cid}: history must be a list")
    for i, turn in enumerate(history):
        role = "user" if i % 2 == 0 else "assistant"
        if not isinstance(turn, dict) or turn.get("role") != role or not isinstance(turn.get("content"), str):
            raise CaseError(f"{cid}: history turn {i + 1} must be a {role} turn with text")
    if len(history) % 2:
        raise CaseError(f"{cid}: history must end with an assistant turn")


def parse_cases(raw) -> list[Case]:
    """The cases in a decoded JSON list. CaseError names the first broken case."""
    if not isinstance(raw, list) or not raw:
        raise CaseError("the cases file must hold a non-empty JSON list")
    cases, seen = [], set()
    for n, item in enumerate(raw, 1):
        cid = item.get("id") if isinstance(item, dict) else None
        if not isinstance(cid, str) or not cid:
            raise CaseError(f"case {n}: needs an id")
        if cid in seen:
            raise CaseError(f"{cid}: the id is used twice")
        seen.add(cid)
        unknown = set(item) - CASE_KEYS
        if unknown:
            raise CaseError(f"{cid}: unknown key {sorted(unknown)[0]!r}")
        if item.get("category") not in CATEGORIES:
            raise CaseError(f"{cid}: category must be one of {', '.join(CATEGORIES)}")
        if not isinstance(item.get("say"), str) or not item["say"].strip():
            raise CaseError(f"{cid}: say must be text")
        _check_history(cid, item.get("history", []))
        _check_rules(cid, item.get("rules"))
        cases.append(Case(cid, item["category"], item["say"], item["rules"], list(item.get("history", []))))
    return cases


def load(path: Path = DEFAULT_PATH) -> tuple[list[Case], str]:
    """The checked cases and the file's sha256 (so two runs can tell they used the same cases)."""
    try:
        data = path.read_bytes()
        raw = json.loads(data.decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise CaseError(f"can't read the cases file {path.name} ({type(exc).__name__})") from None
    return parse_cases(raw), hashlib.sha256(data).hexdigest()

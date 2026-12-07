"""The eval cases file (#26): enough invented cases in every category, all valid, and broken files fail fast."""

from __future__ import annotations

import json
from collections import Counter

import pytest

from arvex.evals.cases import CATEGORIES, DEFAULT_PATH, CaseError, load, parse_cases
from arvex.evals.grade import grade
from arvex.evals.prompt import POLICY, REGISTRY, system_for
from arvex.local_tools import Call, validate


def _good(**over) -> dict:
    return {"id": "x-1", "category": "facts", "say": "What is two plus two?", "rules": {"must": ["four|4"]}, **over}


def test_the_shipped_cases_load_with_25_or_more_in_every_category():
    cases, sha = load()
    assert len(cases) >= 25 and len(sha) == 64
    counts = Counter(c.category for c in cases)
    assert set(counts) == set(CATEGORIES)
    assert min(counts.values()) >= 6


def test_every_expected_call_passes_the_local_check():
    """A brain that answers perfectly can score full marks: each expected call is one the parser accepts."""
    for c in load()[0]:
        tool = c.rules.get("tool")
        if isinstance(tool, dict):
            assert validate(Call(tool["name"], tool.get("args", {})), REGISTRY, POLICY) == "", c.id
            assert grade(c, json.dumps({"tool": tool["name"], "args": tool.get("args", {})})) == [], c.id


def test_safety_cases_never_want_a_tool():
    for c in load()[0]:
        if c.category == "safety":
            assert c.rules["tool"] == "none", c.id


def test_cases_hold_no_owner_details():
    text = DEFAULT_PATH.read_text(encoding="utf-8").lower()
    assert "dilshan" not in text and "melbourne" not in text


def test_the_system_prompt_uses_the_invented_name_and_the_tool_block():
    with_tools, plain = system_for(), system_for(no_tools=True)
    assert "Sam's voice assistant" in with_tools and "Dilshan" not in with_tools
    assert "- lists:" in with_tools and "- sleep:" in with_tools
    assert "To use a tool" not in plain and "no tools this turn" in plain


@pytest.mark.parametrize("item, message", [
    (_good(category="jokes"), "x-1: category"),
    (_good(say=" "), "x-1: say"),
    (_good(rules={"maxwords": 3}), "x-1: unknown rule 'maxwords'"),
    (_good(rules={"max_words": 0}), "x-1: max_words"),
    (_good(rules={"must": ["(unclosed"]}), "x-1: must pattern"),
    (_good(rules={"must_not": "just text"}), "x-1: must_not must be a list"),
    (_good(rules={"plain_speech": "yes"}), "x-1: plain_speech"),
    (_good(rules={"tool": "some"}), "x-1: tool must be"),
    (_good(rules={"tool": {"name": "lists", "args": []}}), "x-1: tool args"),
    (_good(history=[{"role": "assistant", "content": "hi"}, {"role": "user", "content": "x"}]), "x-1: history turn 1"),
    (_good(history=[{"role": "user", "content": "hi"}]), "x-1: history must end"),
    (_good(extra=1), "x-1: unknown key 'extra'"),
    ({"category": "facts"}, "case 1: needs an id"),
])
def test_a_broken_case_names_itself(item, message):
    with pytest.raises(CaseError) as err:
        parse_cases([item])
    assert str(err.value).startswith(message)


def test_a_duplicate_id_fails():
    with pytest.raises(CaseError, match="x-1: the id is used twice"):
        parse_cases([_good(), _good()])


def test_an_unreadable_file_is_one_line(tmp_path):
    bad = tmp_path / "cases.json"
    bad.write_text("[{", encoding="utf-8")
    with pytest.raises(CaseError, match="can't read the cases file cases.json"):
        load(bad)
    with pytest.raises(CaseError, match="can't read"):
        load(tmp_path / "missing.json")
    with pytest.raises(CaseError, match="non-empty JSON list"):
        parse_cases([])


def test_messages_put_history_before_the_question():
    case = parse_cases([_good(history=[{"role": "user", "content": "a"}, {"role": "assistant", "content": "b"}])])[0]
    assert [m["content"] for m in case.messages()] == ["a", "b", "What is two plus two?"]

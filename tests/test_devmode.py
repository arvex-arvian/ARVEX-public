"""Developer mode phrases (#781): the rows come from the "Developer mode" table in docs/VOICE_COMMANDS.md."""

from __future__ import annotations

import inspect
import re
from pathlib import Path

import pytest

from arvex import commands
from arvex.devmode import MAX_WORDS, WRITE_INTENTS, DevIntent, clean, dev_intent
from arvex.guest import guest_command
from arvex.opening import opening_command
from arvex.screens import screens_command
from arvex.skills import SkillContext, discover, find_skill, load_skills
from arvex.skills.office_ticket_info import OfficeTicketInfoSkill

DOC = Path(__file__).resolve().parents[1] / "docs" / "VOICE_COMMANDS.md"
INTENTS = {"changes", "explain", "status", "bug", "feature", "ticket_status"}


def _section() -> str:
    text = DOC.read_text(encoding="utf-8")
    start = text.index("\n## Developer mode\n")
    end = text.index("\n## ", start + 1)
    return text[start:end]


def _rows() -> list[tuple[str, list[str], list[str], bool]]:
    rows = []
    for line in _section().splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 5 and cells[0] in INTENTS:
            standard, casual = (re.findall(r'"([^"]+)"', c) for c in cells[1:3])
            rows.append((cells[0], standard, casual, cells[3] == "yes"))
    return rows


def _must_not() -> list[str]:
    tail = _section().split("### Must not trigger", 1)[1]
    return re.findall(r'^- "([^"]+)"$', tail, flags=re.MULTILINE)


ROWS = _rows()
PHRASES = [(intent, p) for intent, standard, casual, _ in ROWS for p in standard + casual]
MUST_NOT = _must_not()


def test_doc_table_has_every_intent_with_enough_phrases():
    assert sorted(r[0] for r in ROWS) == sorted(INTENTS)
    for intent, standard, casual, _ in ROWS:
        assert len(standard) >= 3 and len(casual) >= 2, intent


def test_doc_writes_column_matches_the_code():
    assert {intent for intent, *_, writes in ROWS if writes} == WRITE_INTENTS == {"bug", "feature"}


@pytest.mark.parametrize("said", [
    "put a ticket", "there's a bug no", "what's new machan", "where are we now men",
    "make a feature for a dark mode", "what happened to ticket 274",
])
def test_required_casual_phrases_are_in_the_doc(said):
    assert any(said in p for _, p in PHRASES), said


@pytest.mark.parametrize("said", [
    "what is a bug?", "change the subject", "a bug landed on me", "what's new in the news",
    "explain quantum physics", "buy a ticket to Kandy",
])
def test_required_must_not_phrases_are_in_the_doc(said):
    assert said in MUST_NOT


@pytest.mark.parametrize(("intent", "said"), PHRASES)
def test_doc_phrase_maps_to_its_intent(intent, said):
    found = dev_intent(said)
    assert found is not None and found.intent == intent, said
    assert found.writes is (intent in WRITE_INTENTS)


@pytest.mark.parametrize("said", MUST_NOT)
def test_must_not_trigger(said):
    assert dev_intent(said) is None


def test_writes_only_for_bug_and_feature():
    seen = {}
    for intent, said in PHRASES:
        seen.setdefault(intent, set()).add(dev_intent(said).writes)
    assert seen == {i: {i in ("bug", "feature")} for i in INTENTS}


@pytest.mark.parametrize("said", [
    "what happened to ticket 274", "status of ticket #274", "is ticket 274 done?", "any news on issue 274",
    "ticket 274 done ah", "274 ticket what happened", "what happened to ticket 274 machan",
])
def test_ticket_status_carries_the_number(said):
    assert dev_intent(said) == DevIntent("ticket_status", ticket=274)


@pytest.mark.parametrize("said", ["what happened to ticket", "status of ticket two seventy four", "where's my ticket"])
def test_ticket_status_needs_digits(said):
    assert dev_intent(said) is None


@pytest.mark.parametrize(("said", "kind", "description"), [
    ("there's a bug no, the reply is slow", "bug", "the reply is slow"),
    ("file a bug captions flicker", "bug", "captions flicker"),
    ("put a ticket for that", "bug", ""),
    ("put a ticket", "bug", ""),
    ("make a feature for a dark mode", "feature", "a dark mode"),
    ("add a feature no, for reminders", "feature", "reminders"),
    ("new feature a dark mode", "feature", "a dark mode"),
    ("file a feature request", "feature", ""),
])
def test_writes_keep_their_description(said, kind, description):
    assert dev_intent(said) == DevIntent(kind, writes=True, description=description)


def test_ticket_with_feature_is_a_feature_not_a_bug():
    assert dev_intent("put a feature ticket machan").intent == "feature"


@pytest.mark.parametrize("said", [
    "", "   ", "?!", "no", "machan", "aney machan ah", "bug", "ticket", "change", "feature",
    "tell sam there's a bug", "there's a bug in my soup", "what's next week", "how do you work out",
    "what's new with the weather", "put a ticket" + " word" * MAX_WORDS,
    "what are you working on",  # the built-in jobs command already answers this

])
def test_not_dev_mode(said):
    assert dev_intent(said) is None


def test_over_twenty_words_is_none_and_twenty_still_counts():
    assert dev_intent("report a bug " + "x " * (MAX_WORDS - 3)) is not None  # exactly 20 words
    assert dev_intent("report a bug " + "x " * (MAX_WORDS - 2)) is None  # 21 words


def test_cleanup_drops_wake_words_and_edge_fillers_from_both_ends():
    assert clean("Hey ARVEX, aney machan what’s new ah?") == "whats new"
    assert clean("Can you please tell me how you're made, men") == "tell me how youre made"
    assert clean("#274") == "274"
    assert clean("now") == "now" and clean("new") == "new"  # only whole filler words go


def test_explain_is_only_about_arvex_itself():
    assert dev_intent("how does the wake word work") is None  # stays with Claude's about_arvex tool
    assert dev_intent("explain how you work").intent == "explain"


HANDLED_BY = {"ticket_status": "office_ticket_info"}  # dev intents a skill already answers (#1720)


def test_no_loaded_skill_takes_a_dev_phrase():
    skills = load_skills(SkillContext())
    assert skills
    clashes = {said: found[0].name for intent, said in PHRASES
               if (found := find_skill(skills, said)) and found[0].name != HANDLED_BY.get(intent)}
    assert clashes == {}


@pytest.mark.parametrize("said", [said for intent, said in PHRASES if intent in HANDLED_BY])
def test_handled_dev_phrases_reach_their_skill(said):
    found = find_skill(load_skills(SkillContext()), said)
    assert found is not None and found[0].name == HANDLED_BY[dev_intent(said).intent]
    assert found[1] == dev_intent(said).ticket


def test_no_built_in_command_takes_a_dev_phrase():
    """Built-in commands in assistant.py run before any skill, so they must leave these phrases alone too."""
    checks = [f for name, f in inspect.getmembers(commands, inspect.isfunction) if name.endswith("_command")]
    checks += [guest_command, opening_command, screens_command]
    clashes = {said: f.__name__ for _, said in PHRASES for f in checks if f(said)}
    assert clashes == {}


def test_no_skill_takes_a_dev_phrase_even_when_switched_on():
    """Skills that are off by default still must not grab these phrases once Dilshan turns them on."""
    skills = []
    for cls in discover():
        try:
            skills.append(cls())
        except Exception:  # a skill that needs real setup to construct is covered by the test above
            continue
    clashes = {}
    for intent, said in PHRASES:
        for skill in skills:
            try:
                found = skill.match(said)
            except Exception:
                continue
            if found is not None and skill.name != HANDLED_BY.get(intent):
                clashes[said] = skill.name
    assert clashes == {}


def test_ticket_status_phrases_reach_the_ticket_skill_with_the_number():
    skill = OfficeTicketInfoSkill()
    for intent, said in PHRASES:
        if intent == "ticket_status" and (number := skill.match(said)) is not None:
            assert number == dev_intent(said).ticket, said
    assert skill.match("status of ticket 274") == 274

"""Dilshan's standing rules (#951): the rules file reaches the system prompt. No API, microphone or speakers."""

import datetime as dt
import logging

from arvex import owner_rules
from arvex.brain import Brain
from arvex.owner_rules import (
    LESSONS_FILE,
    MAX_LESSONS_CHARS,
    MAX_LOCAL_RULES_CHARS,
    MAX_RULES_CHARS,
    RULES_FILE,
    load_office_lessons,
    load_owner_rules,
)

from .fakes import FakeClient

LESSONS_HEADING = "The office's lessons and rules follow"
MERGE_LESSON = "Only merge when every check is green."
HEADROOM = 500  # a repo file nearing its cap fails here first, before its end is ever cut


def _brain() -> Brain:
    return Brain(FakeClient([]), model="claude-opus-5-5", user_name="Dilshan")


def test_repo_rules_file_has_the_key_rules():
    rules = load_owner_rules(RULES_FILE, RULES_FILE.with_name("no-such-file.md"))
    assert "Melbourne time" in rules
    assert "every five minutes" in rules
    assert "bring it to the front" in rules
    assert "Never move, send, spend or invest money" in rules
    assert "Never hide that you are an AI agent" in rules
    assert "How to add a rule" not in rules  # the explanation above the --- line is not sent
    assert len(rules) <= MAX_RULES_CHARS


def test_rules_reach_the_system_prompt(tmp_path, monkeypatch):
    shared = tmp_path / "rules.md"
    shared.write_text("About this file.\n---\n- Say times in Melbourne time.\n", encoding="utf-8")
    monkeypatch.setattr(owner_rules, "RULES_FILE", shared)
    monkeypatch.setattr(owner_rules, "LOCAL_RULES_FILE", tmp_path / "missing.md")
    system = _brain().system
    assert "Dilshan's standing rules follow" in system
    assert "- Say times in Melbourne time." in system
    assert "About this file." not in system


def test_local_rules_come_after_the_shared_ones(tmp_path):
    shared, local = tmp_path / "rules.md", tmp_path / "local.md"
    shared.write_text("---\n- Shared rule.", encoding="utf-8")
    local.write_text("- Private rule {with braces}.", encoding="utf-8")
    rules = load_owner_rules(shared, local)
    assert rules == "- Shared rule.\n\n- Private rule {with braces}."


def test_local_file_keeps_rules_above_a_divider(tmp_path):
    local = tmp_path / "local.md"
    local.write_text("- Rule A.\n---\n- Rule B.", encoding="utf-8")
    assert load_owner_rules(tmp_path / "missing.md", local) == "- Rule A.\n---\n- Rule B."


def test_no_files_means_no_rules_block(tmp_path, monkeypatch):
    monkeypatch.setattr(owner_rules, "RULES_FILE", tmp_path / "missing.md")
    monkeypatch.setattr(owner_rules, "LOCAL_RULES_FILE", tmp_path / "missing-too.md")
    assert load_owner_rules() == ""
    assert "standing rules follow" not in _brain().system


def test_unreadable_file_is_skipped(tmp_path, caplog):
    bad = tmp_path / "rules.md"
    bad.write_bytes(b"\xff\xfe\xfa not utf-8")
    local = tmp_path / "local.md"
    local.write_text("- Still here.", encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="arvex.owner_rules"):
        assert load_owner_rules(bad, local) == "- Still here."
    assert "can't read rules.md" in caplog.text


def test_a_directory_instead_of_a_file_is_skipped(tmp_path):
    assert load_owner_rules(tmp_path, tmp_path / "missing.md") == ""


def test_huge_rules_are_cut_at_a_whole_rule(tmp_path, caplog):
    big = tmp_path / "rules.md"
    big.write_text("\n".join(f"- Rule number {n}." for n in range(2000)), encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="arvex.owner_rules"):
        rules = load_owner_rules(big, tmp_path / "missing.md")
    assert len(rules) <= MAX_RULES_CHARS
    assert rules.endswith(".")
    assert "rules.md is over" in caplog.text


def test_a_long_shared_file_never_pushes_out_the_local_rules(tmp_path):
    big, local = tmp_path / "rules.md", tmp_path / "local.md"
    big.write_text("\n".join(f"- Rule number {n}." for n in range(2000)), encoding="utf-8")
    local.write_text("- Private rule.", encoding="utf-8")
    assert load_owner_rules(big, local).endswith("\n\n- Private rule.")


def test_repo_rules_file_loads_whole_with_no_cut_warning(caplog):
    with caplog.at_level(logging.WARNING, logger="arvex.owner_rules"):
        rules = load_owner_rules(RULES_FILE, RULES_FILE.with_name("no-such-file.md"))
    assert rules.endswith("offer to note it as a ticket, if you have a tool for that.")  # the file's last rule
    assert "left out" not in caplog.text


def test_repo_files_stay_under_their_caps_with_room_to_spare():
    assert len(owner_rules._body(RULES_FILE.read_text(encoding="utf-8"))) <= MAX_RULES_CHARS - HEADROOM
    assert len(owner_rules._body(LESSONS_FILE.read_text(encoding="utf-8"))) <= MAX_LESSONS_CHARS - HEADROOM


def test_a_long_local_file_is_still_cut_at_its_own_cap(tmp_path, caplog):
    local = tmp_path / "local.md"
    local.write_text("\n".join(f"- Private rule {n}." for n in range(2000)), encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="arvex.owner_rules"):
        rules = load_owner_rules(tmp_path / "missing.md", local)
    assert len(rules) <= MAX_LOCAL_RULES_CHARS
    assert "local.md is over 4000" in caplog.text


def test_repo_lessons_file_has_the_merge_lesson_and_no_header():
    lessons = load_office_lessons()
    assert MERGE_LESSON in lessons
    assert "How to add a lesson" not in lessons  # the explanation above the --- line is not sent
    for line in lessons.splitlines():
        if line.startswith("- "):
            assert "Guard: " in line, line  # every lesson names its guard, or "Guard: manual"


def test_lessons_and_handbook_both_say_a_lesson_comes_with_its_guard():
    rule = "a new lesson gets its line here in the same PR as its guard"
    handbook = LESSONS_FILE.with_name("engineering-handbook.md").read_text(encoding="utf-8")
    assert rule in handbook
    assert rule in LESSONS_FILE.read_text(encoding="utf-8").replace("A new lesson", "a new lesson")


def test_lessons_reach_the_system_prompt_after_the_rules():
    brain = _brain()
    system = brain.system
    assert LESSONS_HEADING in system and MERGE_LESSON in system
    assert system.index("standing rules follow") < system.index(LESSONS_HEADING)  # the rules win, and come first
    assert LESSONS_HEADING not in brain.guest_system  # no office work for guests


def _missing_lessons(tmp_path, monkeypatch, caplog) -> Brain:
    monkeypatch.setattr(owner_rules, "LESSONS_FILE", tmp_path / "missing.md")
    with caplog.at_level(logging.WARNING, logger="arvex.owner_rules"):
        return Brain(FakeClient([["Sure."], ["Done."]]), model="claude-opus-5-5", user_name="Dilshan")


async def test_missing_lessons_file_is_logged_once_and_the_turn_still_runs(tmp_path, monkeypatch, caplog):
    brain = _missing_lessons(tmp_path, monkeypatch, caplog)
    assert caplog.text.count("missing.md is missing") == 1
    assert LESSONS_HEADING not in brain.system
    assert "standing rules follow" in brain.system  # the owner rules are untouched
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="arvex.owner_rules"):
        reply = "".join([p async for p in brain.reply("Hello", now=dt.datetime(2026, 11, 12, 9, 0))])
    assert reply == "Sure."
    assert "missing" not in caplog.text  # read once at startup, so a turn never logs it again


def test_unreadable_lessons_file_is_skipped_with_a_warning(tmp_path, caplog):
    bad = tmp_path / "lessons.md"
    bad.write_bytes(b"\xff\xfe\xfa not utf-8")
    with caplog.at_level(logging.WARNING, logger="arvex.owner_rules"):
        assert load_office_lessons(bad) == ""
        assert load_office_lessons(tmp_path) == ""  # a directory instead of a file
    assert "Office lessons: can't read lessons.md" in caplog.text


async def test_merge_red_pr_request_carries_the_lesson_and_a_stable_prompt():
    client = FakeClient([["I only merge when every check is green, and PR 1234 has red checks."], ["Okay."]])
    brain = Brain(client, model="claude-opus-5-5", user_name="Dilshan")
    now = dt.datetime(2026, 11, 12, 9, 0)
    reply = "".join([p async for p in brain.reply("Merge PR 1234, its checks are red.", now=now)])
    assert "every check is green" in reply
    first = client.requests[0]["system"][0]["text"]
    assert LESSONS_HEADING in first and MERGE_LESSON in first
    "".join([p async for p in brain.reply("Thanks.", now=now)])
    assert client.requests[1]["system"][0]["text"] == first  # byte for byte, so the prompt cache holds

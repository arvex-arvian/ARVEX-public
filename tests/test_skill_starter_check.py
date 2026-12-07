""""ARVEX, check the phone starter" (#1968): answered in one sentence from a faked port holder, a fake
data/starter.json and a fake .git. No starter, no HTTP call, no command line spoken."""

from __future__ import annotations

import asyncio
import json

import pytest

from arvex import ports
from arvex.ports import ARVEX, FOREIGN, STARTER, Holder
from arvex.skills import SkillContext, starter_check
from arvex.skills.starter_check import NOT_RUNNING, OLD_CODE, TOO_OLD, UNKNOWN, UP_TO_DATE, StarterCheckSkill

SKILL = StarterCheckSkill()
RUNNING = Holder(31, "pythonw.exe", r"C:\ARVEX\.venv\Scripts\pythonw.exe -m arvex.starter", STARTER)
SHA = "2fa607290123456789abcdef0123456789abcdef"


@pytest.mark.parametrize("text", [
    "ARVEX, check the phone starter", "check the phone starter please", "check the starter",
    "is the starter up to date?", "Is the phone starter up to date", "is the phone starter running?",
    "can you check on the phone starter", "is my phone starter working", "is the starter on the latest code",
    "test the phone starter",
])
def test_it_hears_the_question(text):
    assert SKILL.match(text) == "starter"


@pytest.mark.parametrize("text", [
    "start ARVEX on the PC", "check the weather", "what's using your ports?", "is the phone up to date",
    "check the starter motor on my car and tell me why it clicks", "what is a phone starter",
])
def test_it_leaves_other_questions_alone(text):
    assert SKILL.match(text) is None


@pytest.mark.parametrize("held, record, disk, expected", [
    (RUNNING, {"pid": 31, "version": "2fa607290123"}, "2fa607290123", UP_TO_DATE),
    (RUNNING, {"pid": 31, "version": "2fa607290123"}, "3b5ea6e5aaaa", OLD_CODE),
    (RUNNING, {}, "2fa607290123", TOO_OLD),  # a starter from before #1968 writes no record
    (RUNNING, {"pid": 12, "version": "2fa607290123"}, "2fa607290123", TOO_OLD),  # a record from another starter
    (RUNNING, {"pid": 31, "version": None}, "2fa607290123", UNKNOWN),
    (RUNNING, {"pid": 31, "version": "2fa607290123"}, None, UNKNOWN),
    (None, {"pid": 31, "version": "2fa607290123"}, "2fa607290123", NOT_RUNNING),
    (Holder(42, "node.exe", "node --token ***", FOREIGN), {}, None,
     "Something else holds the starter's port, node.exe."),
    (Holder(7, "", "", ARVEX), {}, None, "Something else holds the starter's port, a program."),
])
def test_each_answer(held, record, disk, expected):
    line = starter_check.starter_line(held, record, disk)
    assert line == expected and "--token" not in line and line.count(". ") == 0  # one sentence


def test_the_skill_reads_the_port_the_record_and_git(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_STARTER_PORT", "8777")
    looked: list[int] = []
    monkeypatch.setattr(ports, "holder", lambda port: looked.append(port) or RUNNING)
    record = tmp_path / "data" / "starter.json"
    record.parent.mkdir()
    record.write_text(json.dumps({"pid": 31, "version": SHA[:12], "since": "x"}), encoding="utf-8")
    (tmp_path / ".git" / "refs" / "heads").mkdir(parents=True)
    (tmp_path / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (tmp_path / ".git" / "refs" / "heads" / "main").write_text(SHA + "\n", encoding="utf-8")
    monkeypatch.setattr(starter_check, "RECORD_FILE", record)
    monkeypatch.setattr(starter_check, "PROJECT_ROOT", tmp_path)
    assert asyncio.run(SKILL.run(SkillContext(), "starter")) == UP_TO_DATE and looked == [8777]
    (tmp_path / ".git" / "refs" / "heads" / "main").write_text("3b5ea6e5" + SHA[8:] + "\n", encoding="utf-8")
    assert asyncio.run(SKILL.run(SkillContext(), "starter")) == OLD_CODE


@pytest.mark.parametrize("content", ["not json", "[1, 2]", None])
def test_a_broken_or_missing_record_is_too_old_not_a_crash(tmp_path, monkeypatch, content):
    record = tmp_path / "starter.json"
    if content is not None:
        record.write_text(content, encoding="utf-8")
    monkeypatch.setattr(ports, "holder", lambda _port: RUNNING)
    assert starter_check.check(8767, record_file=record, root=tmp_path) == TOO_OLD

"""Learning from corrections, on by default (#1065): the voice commands, and the one-time notice the first time a
correction is noted. No microphone, no network: the skill on a temporary data folder."""

import asyncio
import types

import pytest

from arvex.skills import SkillContext
from arvex.skills._mishears_notice import NOTICE, NOTICE_FILE, SAID_KEEP_LEARNING
from arvex.skills.mishears import SAID_OFF_KEPT, SETTING_FILE, MishearSkill, mishear_command


def make(tmp_path, monkeypatch):
    monkeypatch.delenv("ARVEX_MISHEAR_LOG", raising=False)
    skill = MishearSkill()
    ctx = SkillContext(settings=types.SimpleNamespace(db_path=tmp_path / "arvex.db"))
    ctx.assistant = types.SimpleNamespace(transcriber=None)
    assert skill.setup(ctx)
    return skill


async def asked(skill):
    question = skill.take_question()
    await asyncio.sleep(0.05)  # the notice is saved as given in the background
    return question


@pytest.mark.parametrize("text, request_", [
    ("ARVEX, start learning from my corrections", "on"),
    ("Learn from my corrections.", "on"),
    ("start noting my corrections please", "on"),
    ("Stop learning from my corrections", "off"),
    ("don't learn from my corrections", "off"),
    ("Are you learning from my corrections?", "status"),
    ("how many corrections have you noted", "status"),
    ("Forget my corrections", "forget"),
    ("clear my corrections, sir", "forget"),
    ("forget all my corrections", "forget"),
])
def test_commands(text, request_):
    assert mishear_command(text) == request_


@pytest.mark.parametrize("text", [
    "what does learning from my corrections do?", "should I start learning from my corrections today",
    "remember my corrections", "forget my last correction", "forget everything", "forget it",
    "correct me if I'm wrong", "that's a good correction", "",
])
def test_not_commands(text):
    assert mishear_command(text) is None


async def test_the_first_noted_correction_says_so_once_and_no_keeps_learning(tmp_path, monkeypatch):
    skill = make(tmp_path, monkeypatch)
    assert skill.on and skill.take_question() is None  # nothing noted yet, nothing said
    await skill.on_correction("open acex", "open ARVEX")
    question = await asked(skill)
    assert question.line == NOTICE and "on this PC" in NOTICE and "stop" in NOTICE
    assert await question.answer(False) == SAID_KEEP_LEARNING and skill.on
    assert not (tmp_path / SETTING_FILE).exists()  # nothing saved: the default stays
    assert (tmp_path / NOTICE_FILE).is_file()
    await skill.on_correction("play muse it", "play music")
    assert skill.take_question() is None  # once only
    again = make(tmp_path, monkeypatch)  # and never again after a restart
    await again.on_correction("open acex", "open ARVEX")
    later = again.take_question()
    assert later is None or later.line != NOTICE


async def test_yes_to_the_notice_stops_learning_and_is_saved(tmp_path, monkeypatch):
    skill = make(tmp_path, monkeypatch)
    await skill.on_correction("open acex", "open ARVEX")
    question = await asked(skill)
    assert await question.answer(True) == SAID_OFF_KEPT and not skill.on
    assert '"on": false' in (tmp_path / SETTING_FILE).read_text(encoding="utf-8")
    await skill.on_correction("open acex", "open ARVEX")
    assert len((tmp_path / "mishears.jsonl").read_text(encoding="utf-8").splitlines()) == 1  # nothing more noted


async def test_the_notice_waits_while_arvex_is_busy_and_is_given_even_unanswered(tmp_path, monkeypatch):
    skill = make(tmp_path, monkeypatch)
    await skill.on_correction("open acex", "open ARVEX")
    assert skill.take_question(busy=True) is None
    question = await asked(skill)
    assert question.line == NOTICE  # asked when free
    await question.answer(False)  # what silence, an unclear answer or a new request gives
    assert skill.on and (tmp_path / NOTICE_FILE).is_file()


async def test_no_notice_while_learning_is_off(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_MISHEAR_LOG", "off")
    off = MishearSkill()
    ctx = SkillContext(settings=types.SimpleNamespace(db_path=tmp_path / "other" / "arvex.db"))
    assert off.setup(ctx) and not off.on
    await off.on_correction("open acex", "open ARVEX")
    assert off.take_question() is None

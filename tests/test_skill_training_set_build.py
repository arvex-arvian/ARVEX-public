"""#37: "build your training set" by voice, on a temp database. No Claude, no network, nothing leaves tmp_path."""

import json
import os
import socket
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from arvex import training_files, training_set
from arvex.memory import MemoryStore
from arvex.skills import SKILL_FAILED, SkillContext, run_skill, training_set_build
from arvex.skills import _training_set_build_words as words
from arvex.skills.training_set_build import TrainingSetBuildSkill
from arvex.store import Store
from arvex.training_files import DAYS_FILE, EVAL_FILE, TRAIN_FILE, training_dir

SECRET = "the spare key is under the blue flowerpot"
ROWS = [(f"tell me fact number {n} about tea", f"Fact {n}: {SECRET} and tea grows in the hills.", "[]")
        for n in range(20)] + [("turn on the lights", "Done, the lights are on.", '["lights"]'),
                               ("hi", "Hello.", "[]")]


def database(tmp_path: Path, rows=ROWS, on: bool = True) -> tuple[Path, MemoryStore]:
    db = tmp_path / "data" / "arvex.db"
    db.parent.mkdir(exist_ok=True)
    memory = MemoryStore(Store(db))
    memory.store.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('daylog_enabled', ?)", ("1" if on else "0",))
    for user, reply, tools in rows:
        memory.store.execute("INSERT INTO daylog (at, day, source, user_text, reply_text, tools) VALUES (?,?,?,?,?,?)",
                             ("t", "2026-11-02", "voice", user, reply, tools))
    return db, memory


@pytest.fixture
def made(tmp_path):
    db, memory = database(tmp_path)
    yield from _skill(db, memory)


def _skill(db, memory):
    ctx = SkillContext(settings=SimpleNamespace(db_path=db, user_name="Dilshan"), memory=memory)
    skill = TrainingSetBuildSkill()
    assert skill.setup(ctx)
    yield skill, ctx, db
    memory.close()


async def say(skill, ctx, text: str) -> list[str]:
    request = skill.match(text)
    assert request is not None, text
    return [piece async for piece in run_skill(skill, ctx, request)]


def snapshot(db: Path) -> dict[str, bytes]:
    out = training_dir(db)
    return {name: (out / name).read_bytes() for name in (TRAIN_FILE, EVAL_FILE, DAYS_FILE)}


def good_set(db: Path) -> dict[str, bytes]:
    out = training_dir(db)
    out.mkdir(parents=True, exist_ok=True)
    for name, text in ((TRAIN_FILE, '{"messages": []}\n'), (EVAL_FILE, ""), (DAYS_FILE, '["2026-10-01"]')):
        (out / name).write_text(text, encoding="utf-8")
    return snapshot(db)


async def test_voice_and_cli_write_the_same_files_and_counts(made, monkeypatch, capsys):
    skill, ctx, db = made
    assert await say(skill, ctx, "ARVEX, build your training set.") == ["Done. I kept 20 chats and left out 2."]
    by_voice = snapshot(db)
    for name in by_voice:
        (training_dir(db) / name).unlink()
    settings = SimpleNamespace(db_path=db, user_name="Dilshan")
    monkeypatch.setattr("arvex.config.Settings.from_env", classmethod(lambda cls, env_file=None: settings))
    assert training_set.main([]) == 0
    assert snapshot(db) == by_voice and "Kept 20 chats" in capsys.readouterr().out
    assert json.loads(by_voice[DAYS_FILE]) == ["2026-11-02"]


async def test_the_reply_never_holds_chat_text_or_a_path(made):
    skill, ctx, db = made
    for said in ("refresh your training set", "how many chats could you use for training?"):
        line = " ".join(await say(skill, ctx, said))
        assert SECRET not in line and "tea" not in line and str(db.parent) not in line and "jsonl" not in line


async def test_the_dry_run_counts_and_writes_nothing(made):
    skill, ctx, db = made
    assert await say(skill, ctx, "how many chats can you use for training") == [
        "I could use 20 chats and would leave out 2. I haven't changed anything."]
    assert not training_dir(db).exists()
    before = good_set(db)
    await say(skill, ctx, "how many chats could you use for training?")
    assert snapshot(db) == before


@pytest.mark.parametrize("said", ["update your training data", "how many chats could you use for training"])
async def test_a_switched_off_log_leaves_the_set_as_it_was(tmp_path, said):
    db, memory = database(tmp_path, on=False)
    for skill, ctx, _ in _skill(db, memory):
        before = good_set(db)
        assert await say(skill, ctx, said) == [words.SAID_LOG_OFF]
        assert snapshot(db) == before


async def test_an_empty_log_never_overwrites_a_good_set(tmp_path):
    db, memory = database(tmp_path, rows=[("hi", "Hello.", "[]")])  # nothing usable: kept is 0
    for skill, ctx, _ in _skill(db, memory):
        before = good_set(db)
        assert await say(skill, ctx, "build your training set") == [words.SAID_NOTHING]
        assert await say(skill, ctx, "how many chats could you use for training") == [words.SAID_NOTHING_DRY]
        assert snapshot(db) == before


async def test_a_locked_log_says_so_and_keeps_the_set(made, monkeypatch):
    skill, ctx, db = made
    before = good_set(db)

    def locked(path):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(training_set, "read_rows", locked)
    assert await say(skill, ctx, "build your training set") == [words.SAID_UNREADABLE]
    assert snapshot(db) == before


async def test_an_unreadable_switch_says_so_and_keeps_the_set(made):
    skill, ctx, db = made
    before = good_set(db)
    ctx.memory.store.execute("DROP TABLE meta")
    assert await say(skill, ctx, "build your training set") == [words.SAID_UNREADABLE]
    assert snapshot(db) == before


async def test_a_failed_write_never_says_done_and_keeps_every_chat_forgettable(made, monkeypatch):
    skill, ctx, db = made
    good_set(db)
    real, calls = os.replace, []

    def replace(src, dst):
        calls.append(dst)
        if len(calls) == 2:  # after the merged days list, before the chats
            raise PermissionError("file in use")
        real(src, dst)

    monkeypatch.setattr(training_files.os, "replace", replace)
    assert await say(skill, ctx, "build your training set") == [SKILL_FAILED]
    assert snapshot(db)[TRAIN_FILE] == b'{"messages": []}\n'
    assert json.loads(snapshot(db)[DAYS_FILE]) == ["2026-10-01", "2026-11-02"]


def test_the_cli_never_overwrites_a_good_set_with_an_empty_one(tmp_path, monkeypatch, capsys):
    db, memory = database(tmp_path, rows=[("hi", "Hello.", "[]")])
    memory.close()
    before = good_set(db)
    settings = SimpleNamespace(db_path=db, user_name="Dilshan")
    monkeypatch.setattr("arvex.config.Settings.from_env", classmethod(lambda cls, env_file=None: settings))
    assert training_set.main([]) == 0
    assert snapshot(db) == before and "left as it was" in capsys.readouterr().out


async def test_a_slow_build_says_building_it_now_first(made, monkeypatch):
    skill, ctx, db = made
    real = training_set_build.refresh

    def slow(*args):
        time.sleep(0.3)
        return real(*args)

    monkeypatch.setattr(training_set_build, "refresh", slow)
    monkeypatch.setattr(training_set_build, "INTERIM_AFTER", 0.05)
    assert await say(skill, ctx, "rebuild the training set") == [
        words.SAID_BUILDING, "Done. I kept 20 chats and left out 2."]


async def test_a_fast_build_says_only_the_result(made):
    skill, ctx, _ = made
    assert await say(skill, ctx, "could you update your training set now please") == [
        "Done. I kept 20 chats and left out 2."]


async def test_the_build_makes_no_network_call(made, monkeypatch):
    skill, ctx, _ = made

    def blocked(*args, **kwargs):
        raise AssertionError("network used")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    assert (await say(skill, ctx, "build your training set"))[0].startswith("Done.")

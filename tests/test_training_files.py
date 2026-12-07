"""#37: the training set is replaced file by file through temp files, so a failed or crashed write never leaves
chats on disk that the days list doesn't name (and "forget a day" would then miss)."""

import json
import os
from pathlib import Path

import pytest

from arvex import training_files
from arvex.training_files import DAYS_FILE, EVAL_FILE, TRAIN_FILE, forget, training_dir, write

OLD_DAY, NEW_DAY = "2026-10-01", "2026-11-02"


def chat(day: str) -> dict:
    return {"messages": [{"role": "user", "content": f"chat from {day}"}]}


def old_set(db: Path) -> Path:
    out = training_dir(db)
    write(out, [chat(OLD_DAY)], [chat(OLD_DAY)], [OLD_DAY])
    return out


def days_in_chats(out: Path) -> set[str]:
    text = "".join((out / name).read_text(encoding="utf-8") for name in (TRAIN_FILE, EVAL_FILE)
                   if (out / name).exists())
    return {day for day in (OLD_DAY, NEW_DAY) if day in text}


def temps(out: Path) -> list[Path]:
    return [f for f in out.iterdir() if f.name.endswith(training_files.TEMP_SUFFIX)]


def failing_replace(monkeypatch, fail_at: int) -> None:
    real, calls = os.replace, []

    def replace(src, dst):
        calls.append(dst)
        if len(calls) == fail_at:
            raise PermissionError("file in use")
        real(src, dst)

    monkeypatch.setattr(training_files.os, "replace", replace)


@pytest.mark.parametrize("fail_at", [1, 2, 3, 4])
def test_a_failed_write_keeps_every_chat_listed_and_forgettable(tmp_path, monkeypatch, fail_at):
    db = tmp_path / "arvex.db"
    out = old_set(db)
    failing_replace(monkeypatch, fail_at)
    with pytest.raises(OSError):
        write(out, [chat(NEW_DAY)], [chat(NEW_DAY)], [NEW_DAY])
    monkeypatch.undo()
    assert days_in_chats(out) <= set(json.loads((out / DAYS_FILE).read_text(encoding="utf-8")))
    assert temps(out) == []
    assert forget(db, day=max(days_in_chats(out)))  # the new day once any new chats are in
    assert days_in_chats(out) == set()


def test_a_good_write_lists_only_the_new_days_and_leaves_no_temps(tmp_path):
    out = old_set(tmp_path / "arvex.db")
    write(out, [chat(NEW_DAY)], [], [NEW_DAY, NEW_DAY])
    assert json.loads((out / DAYS_FILE).read_text(encoding="utf-8")) == [NEW_DAY]
    assert days_in_chats(out) == {NEW_DAY} and temps(out) == []
    assert not forget(tmp_path / "arvex.db", day=OLD_DAY)


def test_the_next_write_and_forget_clear_a_crashed_writes_temp_files(tmp_path):
    db = tmp_path / "arvex.db"
    out = old_set(db)
    left = out / f".{TRAIN_FILE}.x1{training_files.TEMP_SUFFIX}"
    left.write_text(json.dumps(chat(NEW_DAY)), encoding="utf-8")
    write(out, [chat(OLD_DAY)], [], [OLD_DAY])
    assert temps(out) == []
    left.write_text(json.dumps(chat(NEW_DAY)), encoding="utf-8")
    assert not forget(db, day=NEW_DAY)  # not in the set, but the leftover copy still goes
    assert temps(out) == []


@pytest.mark.parametrize("days_text", [None, "not json", '{"a": 1}'])
def test_chats_from_unknown_days_go_before_a_new_list_could_hide_them(tmp_path, monkeypatch, days_text):
    out = old_set(tmp_path / "arvex.db")
    if days_text is None:
        (out / DAYS_FILE).unlink()
    else:
        (out / DAYS_FILE).write_text(days_text, encoding="utf-8")
    failing_replace(monkeypatch, 2)  # the merged days list is in, the new chats are not
    with pytest.raises(OSError):
        write(out, [chat(NEW_DAY)], [chat(NEW_DAY)], [NEW_DAY])
    assert days_in_chats(out) == set()

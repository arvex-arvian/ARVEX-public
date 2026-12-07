"""Runners read from Gitea's database, opened read only (#1301, #1378, #1634)."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from arvex.watch.office_read import read_runners
from arvex.watch.self_checks import SELF_IDS, RunnerSeen

from .office_selfcheck_helpers import NOW, make_db


def test_runners_are_read_from_the_database_and_dead_rows_left_out(tmp_path):
    seen = int(NOW.timestamp())
    db = make_db(tmp_path / "gitea.db", [(2, "DILSHAN-2", seen, 0, None), (4, "PRIVATE", 0, 0, 0),
                                         (5, "GONE", seen, 0, seen), (6, "OFF", seen, 1, None)])
    assert read_runners(db) == (RunnerSeen("DILSHAN-2", NOW), RunnerSeen("PRIVATE", None))


def test_an_odd_runner_name_stays_watched_by_its_row_id(tmp_path):
    db = make_db(tmp_path / "gitea.db", [(7, "bad name; push me", int(NOW.timestamp()), 0, None)])
    found = read_runners(db)
    assert found == (RunnerSeen("runner-7", NOW),) and f"runner_unseen:{found[0].name}" in SELF_IDS


def test_the_database_is_opened_read_only(tmp_path, monkeypatch):
    db = make_db(tmp_path / "gitea.db", [])
    opened = []
    real = sqlite3.connect
    monkeypatch.setattr(sqlite3, "connect", lambda path, **kw: opened.append((path, kw)) or real(path, **kw))
    read_runners(db)
    (uri, kw), = opened
    assert uri.startswith("file:") and uri.endswith("?mode=ro") and kw["uri"] is True
    with closing(real(uri, uri=True)) as ro, pytest.raises(sqlite3.OperationalError):
        ro.execute("DELETE FROM action_runner")  # that URI can't write


@pytest.mark.parametrize("make", [
    lambda tmp: None,  # no path set
    lambda tmp: tmp / "nowhere" / "gitea.db",  # the file isn't there
    lambda tmp: make_db(tmp / "other.db", [], table="something_else"),  # no such table
    lambda tmp: Path("gitea.db"),  # a relative path
])
def test_a_database_that_cant_be_read_is_unknown(tmp_path, make):
    assert read_runners(make(tmp_path)) is None


def test_a_file_that_is_not_a_database_is_unknown(tmp_path):
    junk = tmp_path / "gitea.db"
    junk.write_bytes(b"this is not sqlite" * 100)
    assert read_runners(junk) is None


def test_a_missing_database_is_not_created(tmp_path):
    read_runners(tmp_path / "gitea.db")
    assert not (tmp_path / "gitea.db").exists()

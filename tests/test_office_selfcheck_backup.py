"""Jobs failed by the nightly backup (#1455, #1634)."""

import json
import sqlite3
from contextlib import closing
from datetime import timedelta

import pytest

from arvex.watch.office_checks import UNKNOWN, Problem
from arvex.watch.office_read import read_backup_night
from arvex.watch.self_checks import SELF_IDS, ZOMBIE_LAG, BackupNight, run_self_checks, self_text

from .office_selfcheck_helpers import NOW, iso, make_db, snapshot, world  # noqa: F401

DAY = "2026-11-05"
STOPPED = NOW.replace(hour=2, minute=3)  # Gitea stopped
BACK = NOW.replace(hour=2, minute=13)  # Gitea and the runners back
NIGHT = f"backup_failed_jobs:{DAY}"


def night(*failed, day=DAY):
    return BackupNight(day, STOPPED, BACK, tuple(failed))


def test_jobs_that_failed_while_gitea_was_down_are_a_problem_with_their_count():
    results = run_self_checks(snapshot(backup=night(STOPPED + timedelta(minutes=1), BACK)), NOW)
    assert results[NIGHT] == Problem(NIGHT, False, 2)


def test_the_window_runs_from_the_stop_to_the_zombie_lag_after_the_end():
    edges = (STOPPED, BACK + ZOMBIE_LAG)  # Gitea marks a lost job failed about 10 min after it is back
    outside = (STOPPED - timedelta(seconds=1), BACK + ZOMBIE_LAG + timedelta(seconds=1))
    assert run_self_checks(snapshot(backup=night(*edges, *outside)), NOW)[NIGHT] == Problem(NIGHT, False, 2)
    assert run_self_checks(snapshot(backup=night(*outside)), NOW)[NIGHT] is None


def test_a_clean_night_is_unknown_until_the_lag_has_passed():
    settling = BACK + ZOMBIE_LAG - timedelta(minutes=1)
    assert run_self_checks(snapshot(backup=night()), settling)[NIGHT] is UNKNOWN
    assert run_self_checks(snapshot(backup=night(BACK)), settling)[NIGHT] == Problem(NIGHT, False, 1)
    assert run_self_checks(snapshot(backup=night()), BACK + ZOMBIE_LAG)[NIGHT] is None


def test_no_window_or_database_is_unknown_and_clears_nothing():
    results = run_self_checks(snapshot(), NOW, ["backup_failed_jobs:2026-11-04"])
    assert results["backup_failed_jobs:2026-11-04"] is UNKNOWN
    assert not [cid for cid, r in results.items() if cid.startswith("backup_failed_jobs:") and r is not UNKNOWN]


def test_an_older_bad_night_clears_only_on_a_clean_night():
    old = "backup_failed_jobs:2026-11-04"
    bad = run_self_checks(snapshot(backup=night(BACK)), NOW, [old])
    assert bad[old] is UNKNOWN and isinstance(bad[NIGHT], Problem)  # never "back to normal" on a second bad night
    clean = run_self_checks(snapshot(backup=night()), NOW, [old])
    assert clean[old] is None and clean[NIGHT] is None


def test_backup_ids_are_ones_the_saved_state_may_hold():
    assert NIGHT in SELF_IDS
    assert "backup_failed_jobs:" not in SELF_IDS and "backup_failed_jobs:7 Nov" not in SELF_IDS


def test_the_backup_push_names_the_night_and_says_when_it_is_back():
    assert "The backup on 2026-11-05 failed 16 office jobs: rerun them." in self_text([Problem(NIGHT, False, 16)], [])
    assert "failed 1 office job: rerun it." in self_text([Problem(NIGHT, False, 1)], [])
    assert "Back to normal: the last backup failed no office jobs." in self_text([], [NIGHT])


def make_jobs_db(path, rows):
    """(status, stopped) rows of Gitea's action_run_job: 1 success, 2 failure, 3 cancelled, 6 running."""
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE action_run_job (id INTEGER PRIMARY KEY, status INTEGER, stopped INTEGER)")
        db.executemany("INSERT INTO action_run_job (status, stopped) VALUES (?, ?)", rows)
        db.commit()
    return path


def write_window(path, **kw):
    window = {"day": DAY, "start": iso(STOPPED - timedelta(minutes=30)), "gitea_stopped": iso(STOPPED),
              "gitea_started": iso(BACK), "end": iso(BACK), "waited_s": 1800, "cap_hit": False, "running_at_stop": []}
    path.write_text(json.dumps({**window, **kw}), encoding="ascii")
    return path


def ts(when):
    return int(when.timestamp())


def test_the_night_is_read_from_the_window_file_and_the_database(tmp_path):
    db = make_jobs_db(tmp_path / "gitea.db", [(2, ts(BACK)), (3, ts(STOPPED)), (1, ts(BACK)), (6, 0),
                                              (2, ts(STOPPED - timedelta(minutes=5)))])  # before the stop: left out
    found = read_backup_night(write_window(tmp_path / "last-window.json"), db)
    assert found == BackupNight(DAY, STOPPED, BACK, (BACK, STOPPED))


def test_a_backup_that_never_stopped_gitea_starts_its_window_at_its_start(tmp_path):
    db = make_jobs_db(tmp_path / "gitea.db", [])
    found = read_backup_night(write_window(tmp_path / "w.json", gitea_stopped=None), db)
    assert found.start == STOPPED - timedelta(minutes=30)


@pytest.mark.parametrize("change", [
    lambda w: w.unlink(),  # no backup has written one yet, or another PC
    lambda w: w.write_text("{not json"),
    lambda w: w.write_text("[]"),
    lambda w: w.write_text(" " * 5000),  # too big
    lambda w: write_window(w, day="7 Nov; rm"),
    lambda w: write_window(w, end=None),  # the backup died before it finished
    lambda w: write_window(w, start="yesterday", gitea_stopped=None),
])
def test_a_window_that_cant_be_read_is_unknown(tmp_path, change):
    db = make_jobs_db(tmp_path / "gitea.db", [])
    window = write_window(tmp_path / "last-window.json")
    change(window)
    assert read_backup_night(window, db) is None


def test_a_database_that_cant_be_read_leaves_the_night_unknown(tmp_path):
    window = write_window(tmp_path / "last-window.json")
    assert read_backup_night(window, tmp_path / "missing.db") is None
    assert not (tmp_path / "missing.db").exists()
    assert read_backup_night(window, make_db(tmp_path / "other.db", [])) is None  # no action_run_job table
    assert read_backup_night(None, None) is None


async def test_a_bad_backup_night_is_told_once_and_once_after_a_clean_night(world, tmp_path):  # noqa: F811
    db = make_jobs_db(tmp_path / "gitea.db", [(2, ts(BACK))] * 3)
    window = write_window(tmp_path / "last-window.json")
    out = await world.run(backup_window=window, gitea_db=db)
    assert NIGHT in out and "failed 3 office jobs" in world.pushes()[0]
    await world.run(hours=1, backup_window=window, gitea_db=db)
    assert len(world.ntfy.sent) == 1  # told once

    nxt = BACK + timedelta(days=1)
    write_window(window, day="2026-11-06", gitea_stopped=iso(nxt - timedelta(minutes=10)), end=iso(nxt))
    await world.run(hours=24, backup_window=window, gitea_db=db)
    assert len(world.ntfy.sent) == 2 and "the last backup failed no office jobs" in world.pushes()[1]
    assert world.saved()["problems"] == {}


async def test_a_pc_without_the_window_file_says_backup_unknown(world, tmp_path):  # noqa: F811
    out = await world.run(backup_window=tmp_path / "none.json", gitea_db=tmp_path / "gitea.db")
    assert "backup unknown" in out and "problems: none" in out and world.ntfy.sent == []

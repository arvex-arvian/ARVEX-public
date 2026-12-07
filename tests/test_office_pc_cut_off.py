"""Jobs cut off mid-way (#1617): the digest counts them, and the health page shows them and the runner mode."""

import importlib.util
import json
import pathlib
import sqlite3
import time

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"


def load(name):
    spec = importlib.util.spec_from_file_location(name, OFFICE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dg, gs = load("digest_guard"), load("guard_status")
NOW = time.mktime((2026, 11, 13, 15, 0, 0, 0, 0, -1))


def empty_gitea(method, path, body=None):
    return []


def digest(monkeypatch, count=None, reader=None, log=None):
    pushed, state = [], {}
    if reader:
        monkeypatch.setattr(dg, "read_cut_off", reader)
    log = [] if log is None else log
    dg.check(empty_gitea, lambda t, m: pushed.append(m), log.append, state, [], now=NOW, free=100.0,
             disk_guard_state=pathlib.Path("no-such-folder") / "x.json", cut_off=count)
    return pushed, state


def test_every_push_says_how_many_jobs_were_cut_off_and_zero_is_shown_as_zero(monkeypatch):
    for count in (0, 5):
        pushed, state = digest(monkeypatch, count)
        assert len(pushed) == 1 and f"Jobs cut off mid-way: {count} in the last 24 hours." in pushed[0]
        assert state["digest"]["cut_off"] == count


def test_an_unreadable_count_is_left_out_not_shown_as_zero(monkeypatch):
    def broken(now, db_path=dg.DB):
        raise OSError("no database")

    logged = []
    pushed, state = digest(monkeypatch, reader=broken, log=logged)
    assert "cut off" not in pushed[0] and state["digest"]["cut_off"] is None
    assert "digest: cut-off count skipped: OSError" in logged


def test_read_cut_off_counts_started_cancelled_tasks_of_the_last_day(tmp_path):
    db = tmp_path / "g.db"
    con = sqlite3.connect(db)
    con.execute("create table action_task (id integer, status integer, started integer, stopped integer)")
    con.executemany("insert into action_task values (?,?,?,?)", [
        (1, 3, NOW - 600, NOW - 300),    # cancelled while running, today: counted
        (2, 3, 0, NOW - 300),            # cancelled before it started: not counted
        (3, 3, NOW - 900000, NOW - 800000),  # days ago
        (4, 2, NOW - 600, NOW - 300),    # failed on its own, not cut off
    ])
    con.commit()
    con.close()
    fresh = load("digest_guard")
    assert fresh.read_cut_off(NOW, f"file:{db.as_posix()}?mode=ro") == 1


def by_name(rows):
    return {r["name"]: r for r in rows}


def test_the_cut_off_row_shows_zero_as_zero_and_red_for_more():
    zero = by_name(gs.rows({"digest": {"cut_off": 0}}, [], NOW))["Jobs cut off mid-way"]
    assert zero["state"] == "ok" and "Jobs cut off mid-way: 0" in zero["detail"]
    few = by_name(gs.rows({"digest": {"cut_off": 1}}, [], NOW))["Jobs cut off mid-way"]
    assert few["state"] == "ok" and "Jobs cut off mid-way: 1" in few["detail"]  # one hand-cancel is not an alarm
    some = by_name(gs.rows({"digest": {"cut_off": 7}}, [], NOW))["Jobs cut off mid-way"]
    assert some["state"] == "alert" and "Jobs cut off mid-way: 7" in some["detail"]
    unknown = by_name(gs.rows({}, [], NOW))["Jobs cut off mid-way"]
    assert "Unknown" in unknown["detail"] and "mid-way: 0" not in unknown["detail"]


def test_the_mode_row_shows_mode_and_capacity_and_goes_red_for_a_restart_that_did_not_finish():
    none = gs.mode_row(None)
    assert none["state"] == "ok" and "No mode set" in none["detail"]
    light = gs.mode_row({"mode": "light", "capacity": {"DILSHAN-3": 1, "DILSHAN-2": 3}, "pending": []})
    assert light["state"] == "ok" and "Light mode" in light["detail"] and "DILSHAN-2 3, DILSHAN-3 1" in light["detail"]
    late = gs.mode_row({"mode": "full", "capacity": {"DILSHAN-2": 10}, "pending": ["DILSHAN-3"]})
    assert late["state"] == "alert" and "DILSHAN-3" in late["detail"]
    assert gs.mode_row({"mode": "nonsense"})["detail"].startswith("No mode set")


def test_the_mode_row_says_which_runner_is_paused_for_a_drain_until_its_mark_ends():
    mode = {"mode": "light", "capacity": {"DILSHAN-2": 3}, "pending": [],
            "draining": {"DILSHAN-2": NOW + 600, "DILSHAN-3": NOW - 1, "X": "junk"}}
    row = gs.mode_row(mode, NOW)
    assert row["state"] == "ok" and "finishes its jobs before a restart: DILSHAN-2." in row["detail"]
    assert "Paused" not in gs.mode_row(mode, NOW + 601)["detail"]


def test_write_puts_the_mode_row_on_the_page_data(tmp_path):
    mode = tmp_path / "mode.json"
    mode.write_text(json.dumps({"mode": "light", "capacity": {"DILSHAN-2": 3}}), encoding="utf-8")
    log = tmp_path / "log.txt"
    log.write_text("", encoding="utf-8")
    none = tmp_path / "none.json"
    gs.write({}, log, 0, tmp_path, NOW, docker_state=none, disk_state=none, free=50.0, speed_state=none,
             mode_state=mode, find_disabled=lambda: None)
    data = json.loads((tmp_path / "guards.json").read_text(encoding="utf-8"))
    assert "Light mode" in by_name(data["rows"])["Runner mode"]["detail"]

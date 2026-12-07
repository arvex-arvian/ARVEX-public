"""Guard status page (#1515): the rows say what the guards found, and a guard that could not run shows as skipped."""

import importlib.util
import json
import pathlib

import pytest

spec = importlib.util.spec_from_file_location(
    "guard_status", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "guard_status.py")
gs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gs)

NOW = 1_800_000_000.0


@pytest.fixture(autouse=True)
def no_real_task_read(monkeypatch):
    """write() would read the real scheduled tasks (#2211); a test that cares passes its own find_disabled."""
    monkeypatch.setattr(gs.guard_page, "find_disabled", lambda: None)


def by_name(rows):
    return {r["name"]: r for r in rows}


def test_a_quiet_office_is_all_ok():
    rows = by_name(gs.rows({"round_seconds": 40, "claude_app": {"starts": []}}, [], NOW))
    states = {r["state"] for n, r in rows.items() if n not in ("Guards on the PRIVATE laptop", "PR clashes")}  # info
    assert rows["PR clashes"]["state"] == "info"  # #1934: a count, never an alarm
    assert states == {"ok"} and "40 seconds" in rows["Delivery Lead round"]["detail"]


def test_stuck_things_runner_problems_and_missed_promises_show_as_alerts():
    state = {"digest": {"told_state": {"keys": ["never", "sent_back"]}},
             "runner_guard": {"offline:DILSHAN-3": NOW - 600, "stuck": NOW - 9000}, "runner_now": ["offline:DILSHAN-3"],
             "promises_told": {"1506:1": NOW - 3600, "1:2": NOW - 3 * 86400},
             "claude_app": {"told_down": True}}
    rows = by_name(gs.rows(state, [], NOW))
    assert rows["Still-stuck digest"]["state"] == "alert" and "2 thing(s)" in rows["Still-stuck digest"]["detail"]
    assert rows["Runner guard"]["state"] == "alert" and "1 runner problem" in rows["Runner guard"]["detail"]
    assert rows["Promise guard"]["state"] == "alert" and "ticket 1506" in rows["Promise guard"]["detail"]
    assert rows["Claude app guard (DILSHAN)"]["state"] == "alert"


def test_a_promise_missed_this_morning_is_history_by_the_evening_green_but_named():
    row = by_name(gs.rows({"promises_told": {"1506:1": NOW - 8 * 3600}}, [], NOW))["Promise guard"]
    assert row["state"] == "ok" and "Earlier today" in row["detail"] and "1506" in row["detail"]


def test_a_paused_office_turns_the_burn_guard_row_red():
    rows = by_name(gs.rows({"digest": {"found": {"paused": "The office is paused (ticket 1600)."}}}, [], NOW))
    assert rows["Usage burn guard"]["state"] == "alert" and "1600" in rows["Usage burn guard"]["detail"]


def test_a_runner_that_came_back_is_green_even_if_it_was_pushed_minutes_ago():
    rows = by_name(gs.rows({"runner_guard": {"offline:DILSHAN-3": NOW - 600}, "runner_now": []}, [], NOW))
    assert rows["Runner guard"]["state"] == "ok"


def test_red_tickets_row_counts_only_causes_still_red_and_shows_a_crash_as_skipped():
    state = {"red_tickets": {"digest:slow": {"number": 2000}, "digest:approved": {"number": 2001, "cleared": NOW}}}
    rows = by_name(gs.rows(state, [], NOW))
    assert "1 ticket(s)" in rows["Red tickets"]["detail"] and gs.red_numbers(state) == [2000]
    rows = by_name(gs.rows(state, ["11 Nov 15:09 red tickets skipped: HTTPError"], NOW))
    assert rows["Red tickets"]["state"] == "skipped"


def test_red_ticket_numbers_that_are_not_ints_never_reach_the_page():
    """#1572: the page builds `ticket_url + n`, so a string, HTML or a bool in a hand-edited state file is dropped."""
    state = {"red_tickets": {"a": {"number": "<img src=x onerror=alert(1)>"}, "b": {"number": "7"},
                             "c": {"number": True}, "d": {"number": 7.0}, "e": {"number": 2002}}}
    assert gs.red_numbers(state) == [2002]
    assert gs.red_numbers({"red_tickets": {"a": {"number": "<b>"}}}) == []


def test_an_empty_digest_this_round_is_green_while_its_all_clear_waits():
    state = {"digest": {"found": {}, "told_state": {"keys": ["slow"], "empty": 1}}}
    assert by_name(gs.rows(state, [], NOW))["Still-stuck digest"]["state"] == "ok"


def test_the_docker_row_is_red_for_an_outage_and_for_a_planned_pause_left_on_too_long():
    def row(docker):
        return by_name(gs.rows({}, [], NOW, docker))["Docker guard"]

    assert row(None)["state"] == "ok" and "runners are on" in row({})["detail"]
    outage = row({"paused_by": "guard", "since": NOW - 600, "runners": ["DILSHAN-2", "DILSHAN-3"]})
    assert outage["state"] == "alert" and "DILSHAN-2, DILSHAN-3" in outage["detail"]
    assert row({"paused_by": "plan", "since": NOW - 600, "runners": ["DILSHAN-2"]})["state"] == "ok"
    late = row({"paused_by": "plan", "since": NOW - 3 * 3600, "runners": ["DILSHAN-2"]})
    assert late["state"] == "alert" and "forgotten" in late["detail"]


def test_a_pause_says_the_runners_are_held_since_when_and_why():
    """#1687: work mode shows on the page with its time and kind, for every kind of pause."""
    since = gs.time.strftime("%I:%M%p", gs.time.localtime(NOW - 600)).lstrip("0").lower()
    for kind, state in (("plan", "ok"), ("guard", "alert"), ("disk", "ok")):
        row = gs.docker_row({"paused_by": kind, "since": NOW - 600, "runners": ["DILSHAN-2"]}, NOW)
        assert row["state"] == state and row["detail"].startswith(f"Work mode: runners held since {since} ({kind}).")
    assert "held" not in gs.docker_row({"paused_by": None}, NOW)["detail"]


def test_a_runner_running_while_paused_turns_the_row_red():
    paused = {"paused_by": "plan", "since": NOW - 600, "runners": ["DILSHAN-2", "DILSHAN-3"]}
    row = by_name(gs.rows({}, [], NOW, paused, running=["DILSHAN-3"]))["Docker guard"]
    assert row["state"] == "alert" and "DILSHAN-3 is running anyway" in row["detail"]
    unknown = gs.docker_row(paused, NOW, None)
    assert unknown["state"] == "ok" and "Could not check" in unknown["detail"]


def test_write_looks_for_runner_processes_only_while_paused(tmp_path):
    asked = []

    def find_running():
        asked.append(1)
        return ["DILSHAN-2"]

    docker = tmp_path / "docker_guard_state.json"
    for st, red in (({}, False), ({"paused_by": "plan", "since": NOW - 60, "runners": ["DILSHAN-2"]}, True)):
        docker.write_text(json.dumps(st), encoding="utf-8")
        gs.write({}, tmp_path / "none.log", 0, out_dir=tmp_path, now=NOW, docker_state=docker,
                 disk_state=tmp_path / "none.json", free=80.0, speed_state=tmp_path / "none.json",
                 find_running=find_running)
        row = by_name(json.loads((tmp_path / "guards.json").read_text(encoding="utf-8"))["rows"])["Docker guard"]
        assert len(asked) == red and (row["state"] == "alert") == red


def test_write_reads_the_runner_tasks_only_with_no_pause_and_shows_a_disabled_one_red(tmp_path):
    asked = []

    def find_disabled():
        asked.append(1)
        return ["DILSHAN-3"]

    docker = tmp_path / "docker_guard_state.json"
    for st, red in (({}, True), ({"paused_by": "plan", "since": NOW - 60, "runners": ["DILSHAN-3"]}, False)):
        asked.clear()
        docker.write_text(json.dumps(st), encoding="utf-8")
        gs.write({}, tmp_path / "none.log", 0, out_dir=tmp_path, now=NOW, docker_state=docker,
                 disk_state=tmp_path / "none.json", free=80.0, speed_state=tmp_path / "none.json",
                 find_running=lambda: [], find_disabled=find_disabled)
        row = by_name(json.loads((tmp_path / "guards.json").read_text(encoding="utf-8"))["rows"])["Docker guard"]
        assert len(asked) == red and (row["state"] == "alert") == red
        assert ("DILSHAN-3" in row["detail"] and "/ENABLE" in row["detail"]) == red


def test_a_guard_that_could_not_run_this_round_shows_as_skipped():
    rows = by_name(gs.rows({}, ["11 Nov 15:09 promise guard skipped: HTTPError"], NOW))
    assert rows["Promise guard"]["state"] == "skipped" and rows["Runner guard"]["state"] == "ok"


def test_write_reads_only_this_rounds_log_lines_and_makes_both_files(tmp_path):
    log = tmp_path / "delivery-lead.log"
    log.write_text("11 Nov 14:00 digest skipped: TimeoutError\n", encoding="utf-8")
    offset = log.stat().st_size
    with log.open("a", encoding="utf-8") as f:
        f.write("11 Nov 15:09 nothing approved to merge\n")
    gs.write({"round_seconds": 12}, log, offset, out_dir=tmp_path, now=NOW, docker_state=tmp_path / "none.json",
             disk_state=tmp_path / "none.json", free=80.0,
             speed_state=tmp_path / "none.json")  # the office PC's own state files must not decide this
    data = json.loads((tmp_path / "guards.json").read_text(encoding="utf-8"))
    assert data["epoch"] == int(NOW) and by_name(data["rows"])["Still-stuck digest"]["state"] == "ok"
    assert "guards.json" in (tmp_path / "guards.html").read_text(encoding="utf-8")
    assert not (tmp_path / "guards.tmp").exists()
    history = json.loads((tmp_path / "guards-history.json").read_text(encoding="utf-8"))
    assert history == [{"t": int(NOW), "s": {name: "o" for name in history[0]["s"]}}]
    assert "Guards on the PRIVATE laptop" not in history[0]["s"]


def test_history_keeps_seven_days_and_one_letter_per_guard():
    old = [{"t": int(NOW - 8 * 86400), "s": {}}, {"t": int(NOW - 3600), "s": {"Runner guard": "o"}}]
    rows = [{"name": "Runner guard", "state": "alert"}, {"name": "Promise guard", "state": "skipped"},
            {"name": "Guards on the PRIVATE laptop", "state": "info"}]
    kept = gs.remember(old, rows, NOW)
    assert [h["t"] for h in kept] == [int(NOW - 3600), int(NOW)]
    assert kept[-1]["s"] == {"Runner guard": "a", "Promise guard": "s"}


def test_the_power_row_says_plugged_in_or_on_battery_with_the_percent():
    def row(battery, lines=()):
        return by_name(gs.rows({}, list(lines), NOW, battery=battery))["Power (DILSHAN)"]

    assert row(None)["state"] == "ok" and "not run" in row(None)["detail"]
    plugged = row({"last": {"ac": True, "pct": 80, "at": 1}})
    assert plugged["state"] == "ok" and plugged["detail"] == "Plugged in."
    low = row({"last": {"ac": False, "pct": 43, "at": 1}, "on_battery": True})
    assert low["state"] == "alert" and "On battery 43%" in low["detail"]
    paused = row({"last": {"ac": False, "pct": 12, "at": 1}, "paused_by": "battery"})
    assert "Runners are paused" in paused["detail"]
    assert row({"last": None})["state"] == "info"
    assert row({"last": None}, ["15 Nov 10:00 battery guard skipped: OSError"])["state"] == "skipped"


def test_the_power_row_alerts_while_the_battery_guard_holds_the_runners_whatever_the_reading():
    def row(battery):
        return by_name(gs.rows({}, [], NOW, battery=battery))["Power (DILSHAN)"]

    for last in (None, {"ac": True, "pct": 80, "at": 1}):
        held = row({"last": last, "paused_by": "battery", "runners": ["DILSHAN-2"]})
        assert held["state"] == "alert" and "DILSHAN-2" in held["detail"] and "paused" in held["detail"]


def test_write_reads_the_battery_guards_file(tmp_path):
    log = tmp_path / "delivery-lead.log"
    log.write_text("", encoding="utf-8")
    battery = tmp_path / "battery_guard_state.json"
    battery.write_text('{"on_battery": true, "last": {"ac": false, "pct": 37, "at": 1}}', encoding="utf-8")
    gs.write({}, log, 0, out_dir=tmp_path, now=NOW, docker_state=tmp_path / "none.json",
             disk_state=tmp_path / "none.json", free=80.0, speed_state=tmp_path / "none.json", battery_state=battery)
    rows = by_name(json.loads((tmp_path / "guards.json").read_text(encoding="utf-8"))["rows"])
    assert rows["Power (DILSHAN)"]["detail"].startswith("On battery 37%")


def test_the_disk_row_follows_arvexs_disk_guard_and_falls_back_to_a_direct_read():
    def row(disk, free):
        return by_name(gs.rows({}, [], NOW, None, disk, free))["Disk space (C:)"]

    assert row({"low": False}, 57.0)["state"] == "ok" and "57 GB free" in row({"low": False}, 57.0)["detail"]
    assert row({"low": True}, 0.5)["state"] == "alert"
    assert row(None, 60.0)["state"] == "ok" and "not installed" in row(None, 60.0)["detail"]
    assert row(None, 4.0)["state"] == "alert"


def test_an_empty_queue_alone_is_not_an_alert_and_says_it_waits():
    """#2139 (#1763 review): the empty queue is a question for Dilshan, not something stuck."""
    row = by_name(gs.rows({"digest": {"found": {"empty": "The office queue is empty"}}}, [], NOW))["Still-stuck digest"]
    assert row["state"] == "ok" and "waits for you to pick work" in row["detail"]
    row = by_name(gs.rows({"digest": {"found": {"empty": "e", "never": "Two tickets can never start"}}}, [], NOW))
    assert row["Still-stuck digest"]["state"] == "alert" and "1 thing(s)" in row["Still-stuck digest"]["detail"]
    told = by_name(gs.rows({"digest": {"told_state": {"keys": ["empty"]}}}, [], NOW))["Still-stuck digest"]
    assert told["state"] == "ok"  # before the digest's first run this round, the last thing told counts the same way

"""Daily summary (#1594): the 10am and 5pm self-check from the office's own state files. Fake files in tmp_path and a
fixed clock: nothing here reads the real PC, talks to Gitea or sends a push."""

import json
import os
import pathlib
import subprocess
import sys
import time
from datetime import datetime, timezone

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE))

import daily_summary as ds  # noqa: E402

NOW = time.mktime((2026, 12, 1, 10, 0, 0, 0, 0, -1))  # 10am on the PC clock
TODAY = "2026-12-01"
H = 3600


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat()


class Files:
    """The office's state files, all fine, in tmp_path. Change one, then `lines()` or `text()`."""

    def __init__(self, tmp_path):
        self.paths = {k: tmp_path / v.name for k, v in ds.PATHS.items()}
        self.topup = {}
        self.write("usage", {"usage": {"rules": {"mode": "normal", "actual": 41.0, "line": 40.0,
                                                 "drift": 1.0, "checked_at": iso(NOW - 2 * H)}}})
        self.write("lead", {"fresh_rounds": {"now": {"at": NOW - 300, "free": 0, "slots": 8, "waiting": 0,
                                                     "paused": "", "started": 0, "open": 3}}})
        self.write("starve", {"ready": {"n": 12, "at": NOW - 300}})
        self.write("history", {"events": {"pr_merged": {"10": iso(NOW - H), "11": iso(NOW - 23 * H),
                                                        "12": iso(NOW - 30 * H)}}})
        self.write("guards", {"epoch": NOW - 300, "rows": [{"name": "Speed", "state": "ok"},
                                                           {"name": "Milestones", "state": "ok"}], "tickets": []})
        self.write("milestones", {"date": TODAY, "found": 3, "fixed": 2, "closed": 1, "parked": 0,
                                  "unclassified": []})
        self.write("nightly", {"run": 9, "at": NOW - 8 * H - 34 * 60, "passed": True, "jobs": 6, "ticket": None})

    def write(self, key, data):
        self.paths[key].write_text(json.dumps(data) if not isinstance(data, str) else data, encoding="utf-8")
        if key == "history":  # HQ's refresh rewrote it 5 minutes ago
            os.utime(self.paths[key], (NOW - 300, NOW - 300))

    def lines(self):
        return ds.build(NOW, self.paths, self.topup)

    def text(self):
        return ds.render(self.lines())


@pytest.fixture
def files(tmp_path):
    return Files(tmp_path)


def test_everything_ok(files):
    assert files.text() == "\n".join([
        "✅ Usage 41% against the line 40%: on plan.",
        "✅ Slots: 8 busy of 8.",
        "✅ Queue: 12 tickets ready.",
        "✅ Merges: 2 in the last 24 h.",
        "✅ Guards: none red.",
        "✅ Tickets without milestone: 3 found, 2 fixed, 1 closed.",
        "✅ Last night's full run: passed at 01:26, 6 jobs."])


def red(files, names, runner_now=(), filed=None, found=None):
    """Red rows on guards.json, and what red_tickets.py saw and filed in the Delivery Lead's state."""
    files.write("guards", {"epoch": NOW - 300, "tickets": [], "rows": [{"name": n, "state": "alert"} for n in names]
                           + [{"name": "Milestones", "state": "ok"}]})
    files.write("lead", {"fresh_rounds": {"now": {"at": NOW - 300, "free": 0, "slots": 8, "waiting": 0}},
                         "runner_now": list(runner_now), "digest": {"found": found or {}},
                         "red_tickets": filed or {}})
    return files.lines()[4]


def test_a_red_guard_with_its_own_ticket_says_what_covers_it_and_the_push_is_normal(files):
    line = red(files, ["Runner guard"], ["offline:DILSHAN-3"], {"runner:offline:DILSHAN-3": {"number": 1571}})
    assert line == ("done", "Guards red: Runner guard. Tickets open for Runner guard: #1571.")
    calls = []
    ds.push(files.lines(), run=lambda args, **kw: calls.append(args))
    assert "--high" not in calls[0] and calls[0][calls[0].index("--title") + 1] == "ARVEX office summary"


def test_one_red_covered_and_one_not_needs_dilshan(files):
    line = red(files, ["Runner guard", "Promise guard"], ["offline:DILSHAN-3"],
               {"runner:offline:DILSHAN-3": {"number": 1571}})
    assert line == ("dilshan", "Guards red: Runner guard, Promise guard. Tickets open for Runner guard: #1571. "
                               "No ticket covers Promise guard: needs Dilshan.")


@pytest.mark.parametrize("why, row, runner_now, filed, found", [
    ("red_tickets never files for this row", "Speed", (), {"digest:approved": {"number": 9}},
     {"approved": "Approved PRs wait."}),
    ("the cap left the second runner without one", "Runner guard", ("offline:A", "offline:B"),
     {"runner:offline:A": {"number": 9}}, None),
    ("its ticket is from before it went green", "Runner guard", ("offline:A",),
     {"runner:offline:A": {"number": 9, "cleared": NOW}}, None),
    ("its ticket waits for Dilshan", "Still-stuck digest", (), {"digest:dry": {"number": 9}},
     {"dry": "Nothing queued can start."}),
    ("its ticket closed but the red stayed", "Runner guard", ("offline:A",),
     {"runner:offline:A": {"number": 9, "told_closed": True}}, None),
    ("its comeback ticket waits for Dilshan", "Runner guard", ("offline:A",),
     {"runner:offline:A": {"number": 9, "comebacks": 2}}, None),
    ("red_tickets saw no cause for it", "Runner guard", (), {}, None),
])
def test_a_red_row_without_its_own_open_ticket_needs_dilshan(files, why, row, runner_now, filed, found):
    assert red(files, [row], runner_now, filed, found)[0] == "dilshan", why


def test_every_kind_of_row_red_tickets_files_for_can_be_covered(files):
    line = red(files, ["Still-stuck digest", "Disk space (C:)", "Claude app guard (DILSHAN)"], (),
               {"digest:approved": {"number": 7}, "digest:disk": {"number": 1528}, "claude_app": {"number": 8}},
               {"approved": "Approved PRs wait."})
    files.write("lead", {**json.loads(files.paths["lead"].read_text(encoding="utf-8")),
                         "claude_app": {"told_down": True}})
    names = "Still-stuck digest, Disk space (C:), Claude app guard (DILSHAN)"
    assert files.lines()[4] == ("done", f"Guards red: {names}. Tickets open for {names}: #7, #8, #1528.")
    assert line[0] == "dilshan"  # before the app guard's cause was saved, its row had no ticket


def test_a_red_guard_no_ticket_covers_needs_dilshan_and_pushes_high(files):
    files.write("guards", {"epoch": NOW - 300, "rows": [{"name": "Disk space (C:)", "state": "alert"},
                                                        {"name": "Speed", "state": "alert"}], "tickets": []})
    lines = files.lines()
    assert ds.render(lines).splitlines()[4] == ("❗ Guards red: Disk space (C:), Speed. "
                                                "No ticket covers Disk space (C:), Speed: needs Dilshan.")
    sent = []

    def run(args, **kw):
        sent.append((args, pathlib.Path(args[-1]).read_text(encoding="utf-8"), kw))

    ds.push(lines, run=run)
    args, body, kw = sent[0]
    assert "--high" in args and args[args.index("--title") + 1] == "ARVEX office: needs you"
    assert body == ds.render(lines) and kw == {"check": True, "timeout": 60}


def test_an_empty_queue_the_top_up_cannot_fill_needs_dilshan(files):
    files.write("starve", {"ready": {"n": 2, "at": NOW - 300}})
    assert files.lines()[2] == ("done", "Queue: 2 tickets ready: the hourly top-up adds more (#1725).")
    files.topup = {"problems": {"queue_dry": {}}, "unreadable_runs": 0, "last_run": iso(NOW - 1800)}
    assert files.lines()[2] == ("dilshan", "Queue: 2 tickets ready and the top-up has nothing safe to add: "
                                           "needs Dilshan to pick work.")


def test_idle_slots_with_ready_tickets_and_a_pause(files):
    files.write("lead", {"fresh_rounds": {"now": {"at": NOW - 60, "free": 5, "slots": 8, "waiting": 0, "paused": ""}}})
    assert files.lines()[1] == ("done", "Slots: 3 busy of 8, 5 idle with 12 tickets ready: the starve guard "
                                        "watches it (#2277).")
    files.write("lead", {"fresh_rounds": {"now": {"at": NOW - 60, "free": 8, "slots": 8, "waiting": 0,
                                                  "paused": "quiet hours"}}})
    assert files.lines()[1] == ("ok", "Slots: 0 busy of 8, the office is paused on purpose.")


@pytest.mark.parametrize("mode, state, says", [
    ("boost", "done", "under the line, so the manager starts extra developer slots (#1169)."),
    ("no-ideas", "done", "over the line, so ideas and research wait (#1169)."),
    ("essential", "done", "well over the line, so only essential work runs (#1169)."),
])
def test_each_usage_mode_says_what_the_office_does(files, mode, state, says):
    files.write("usage", {"usage": {"rules": {"mode": mode, "actual": 30, "line": 40.5, "checked_at": iso(NOW)}}})
    assert files.lines()[0] == (state, f"Usage 30% against the line 40.5%: {says}")


def test_no_merges_and_unplaced_tickets(files):
    files.write("history", {"events": {"pr_merged": {"12": iso(NOW - 30 * H)}}})
    files.write("milestones", {"date": TODAY, "found": 4, "fixed": 1, "closed": 1, "unclassified": [7, 8]})
    lines = files.lines()
    assert lines[3] == ("done", "Merges: 0 in the last 24 h: stuck merges are #1562.")
    assert lines[5] == ("dilshan", "Tickets without milestone: 4 found, 1 fixed, 1 closed, 2 could not be "
                                   "classified: needs Dilshan.")


def test_missing_files_are_unknown_and_the_block_still_prints(tmp_path, capsys, monkeypatch):
    paths = {k: tmp_path / "gone" / v.name for k, v in ds.PATHS.items()}
    assert ds.render(ds.build(NOW, paths, {})) == "\n".join([
        "❔ Usage against the week plan: unknown.",
        "❔ Slots: unknown.",
        "❔ Queue: unknown.",
        "❔ Merges: unknown.",
        "❔ Guards: unknown.",
        "❔ Tickets without milestone: not checked yet today.",
        "❔ Last night's full run: unknown."])
    monkeypatch.setattr(ds, "PATHS", paths)
    monkeypatch.setattr(ds.queue_empty, "topup_state", lambda: None)
    assert ds.main([]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 7


def test_old_broken_and_odd_files_are_unknown_never_a_crash(files):
    files.write("usage", {"usage": {"rules": {"mode": "normal", "actual": 41, "line": 40,
                                              "checked_at": iso(NOW - 25 * H)}}})  # over a day old
    files.write("lead", "{cut off")
    files.write("starve", {"ready": {"n": 12, "at": NOW - H}})  # the starve guard stopped an hour ago
    files.write("history", {"events": {"pr_merged": {"10": iso(NOW - H)}}})
    os.utime(files.paths["history"], (NOW - 2 * H, NOW - 2 * H))  # HQ's refresh stopped
    files.write("guards", {"epoch": NOW - 300, "rows": "not a list"})
    files.write("milestones", [1, 2])
    files.write("nightly", "{cut off")
    assert [state for state, _ in files.lines()] == ["unknown"] * 7


def test_a_line_that_raises_is_unknown(files, monkeypatch):
    monkeypatch.setattr(ds, "guards_line", lambda page, lead, now: 1 / 0)
    assert files.lines()[4] == ("unknown", "Guards: unknown.")


@pytest.mark.parametrize("ready", [[12], "12", 12])
def test_an_odd_ready_entry_is_unknown_and_the_block_still_prints(files, ready):
    files.write("starve", {"ready": ready})
    assert [state for state, _ in files.lines()] == ["ok", "ok", "unknown", "ok", "ok", "ok", "ok"]


def test_usage_plan_check_off_is_told_apart_from_a_missing_file(files):
    files.write("usage", {"usage": {"rules": {"mode": "off", "actual": None, "line": 40, "checked_at": iso(NOW)}}})
    assert files.lines()[0] == ("unknown", "Usage against the week plan: plan check off, no usable usage figure.")


def test_only_numbers_and_guard_names_go_out(files):
    line = red(files, ["C:\\Users\\dilsh\\token=abc123 secret title", "Runner guard"], ["offline:A"],
               {"runner:offline:A": {"number": 1571}})
    assert line == ("dilshan", "Guards red: a guard, Runner guard. Tickets open for Runner guard: #1571. "
                               "No ticket covers a guard: needs Dilshan.")


def test_a_failed_push_returns_1(files, monkeypatch):
    lines = files.lines()
    monkeypatch.setattr(ds, "build", lambda: lines)

    def boom(lines):
        raise subprocess.TimeoutExpired("notify", 60)

    monkeypatch.setattr(ds, "push", boom)
    assert ds.main(["--push"]) == 1

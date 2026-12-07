"""Short office report (#2374): the 10am and 5pm push. Fake files in tmp_path, a fake Gitea `call` and a fixed
Melbourne clock: nothing here reads the real PC, talks to Gitea or sends a push."""

import datetime as dt
import json
import os
import pathlib
import sys

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE))

import daily_report as dr  # noqa: E402
import daily_summary as ds  # noqa: E402


def mel(day, hour, minute=0):
    """An epoch at `hour:minute` Melbourne time (the PC clock where there is no tz database)."""
    return dt.datetime(2026, 12, day, hour, minute, tzinfo=dr.MELBOURNE).timestamp()


NOW = mel(4, 10, 2)  # the 10am run: 17:00 on 3 Dec to 10:00 on 4 Dec
H = 3600


def iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat()


class Gitea:
    """A fake Gitea: open PRs and main-red tickets. `fail` makes every GET raise, as a timeout would."""

    def __init__(self, prs=(), tickets=(), fail=False):
        self.prs, self.tickets, self.fail, self.paths = list(prs), list(tickets), fail, []

    def __call__(self, method, path):
        assert method == "GET"
        self.paths.append(path)
        if self.fail:
            raise TimeoutError("timed out")
        return self.prs if path.startswith("/pulls") else self.tickets


def pr(*labels):
    return {"number": 1, "labels": [{"name": n} for n in labels]}


def red(n, check, created, closed):
    return {"number": n, "title": f"Bug: main is red: {check}", "created_at": iso(created),
            "state": "closed" if closed else "open"}


@pytest.fixture
def paths(tmp_path):
    return make_paths(tmp_path)


def make_paths(tmp_path):
    """The office files the report reads, fresh at NOW (also used by test_office_pc_daily_report_main.py)."""
    p = {k: tmp_path / v.name for k, v in ds.PATHS.items()}
    p["starve"].write_text(json.dumps({"ready": {"n": 7, "at": NOW - 300}}), encoding="utf-8")
    p["usage"].write_text(json.dumps({"usage": {"rules": {"mode": "normal", "actual": 41.0, "line": 40.0,
                                                          "checked_at": iso(NOW - 2 * H)}}}), encoding="utf-8")
    events = {"pr_merged": {"1": iso(mel(3, 16, 59)), "2": iso(mel(3, 17)), "3": iso(mel(4, 9, 59)),
                            "4": iso(mel(4, 10, 1))},
              "ticket_opened": {"5": iso(mel(3, 18)), "6": iso(mel(3, 12))}}
    write_history(p, {"events": events}, NOW - 300)
    return p


def write_history(p, data, mtime):
    p["history"].write_text(json.dumps(data), encoding="utf-8")
    os.utime(p["history"], (mtime, mtime))


@pytest.fixture
def incidents(tmp_path):
    folder = tmp_path / "incidents"
    folder.mkdir()
    return folder


@pytest.mark.parametrize("now, start, end, label", [
    (NOW, mel(3, 17), mel(4, 10), "17:00 to 10:00"),
    (mel(4, 17), mel(4, 10), mel(4, 17), "10:00 to 17:00"),
    (mel(4, 23, 30), mel(4, 10), mel(4, 17), "10:00 to 17:00"),  # a late run keeps the fixed bounds
    (mel(4, 8), mel(3, 10), mel(3, 17), "10:00 to 17:00"),  # a manual run before 10am: yesterday's day window
    (mel(4, 16, 59), mel(3, 17), mel(4, 10), "17:00 to 10:00"),
])
def test_window_is_the_last_one_that_ended(now, start, end, label):
    assert dr.window(now) == (start, end, label)


def test_report_lines_in_order_and_counted_inside_the_window(paths, incidents):
    gitea = Gitea(prs=[pr("changes-requested"), pr("changes-requested", "waiting-on-dilshan"), pr("ready-to-merge")],
                  tickets=[red(90, "CI / test", mel(3, 20), closed=True),
                           red(91, "Security / scan", mel(4, 9), closed=False),
                           red(80, "CI / test", mel(3, 9), closed=True)])  # before the window: not counted
    label, lines = dr.build(NOW, paths, gitea, incidents)
    assert label == "17:00 to 10:00"
    assert lines == ["17:00 to 10:00: 7 tickets ready to build.",
                     "PRs merged: 2.",  # 17:00 counts, 10:01 is after the window, 16:59 before it
                     "Tickets created: 1.",
                     "PRs now: 2 sent back, 1 of them parked waiting on you.",
                     "Main red: 2 breaks: CI #90 fixed, Security #91 still red.",
                     "Usage 41% against the line 40%: on plan.",
                     "Issue: Main still red: Security #91."]


def test_whole_push_is_at_most_ten_lines_with_one_link(paths, incidents):
    for n in range(5):
        (incidents / f"{300 + n}-2026-12-04-again.md").write_text(f"- **Repeat of**: {200 + n}\n", encoding="utf-8")
    gitea = Gitea(tickets=[red(91, "CI / test", mel(4, 9), closed=False)])
    text = dr.render(dr.build(NOW, paths, gitea, incidents)[1])
    assert len(text.splitlines()) == 10
    assert text.splitlines()[-1] == f"Full report: {dr.LINK}"
    assert text.count("http") == 1
    assert "Issue: 4 more issues: see the full report." in text


def test_no_issues_says_none(paths, incidents):
    lines = dr.build(NOW, paths, Gitea(), incidents)[1]
    assert lines[-2:] == ["Usage 41% against the line 40%: on plan.", "Issues: none."]
    assert lines[4] == "Main red: no breaks."


def test_stale_or_missing_history_is_unknown_and_the_report_still_builds(paths, incidents):
    write_history(paths, json.loads(paths["history"].read_text()), NOW - 2 * H)
    lines = dr.build(NOW, paths, Gitea(), incidents)[1]
    assert lines[1:3] == ["PRs merged: unknown.", "Tickets created: unknown."]
    paths["history"].unlink()
    paths["starve"].write_text("{broken", encoding="utf-8")
    lines = dr.build(NOW, paths, Gitea(), incidents)[1]
    assert lines[:3] == ["17:00 to 10:00: unknown tickets ready to build.", "PRs merged: unknown.",
                         "Tickets created: unknown."]


@pytest.mark.parametrize("call", [Gitea(fail=True), None, lambda method, path: {"message": "not found"}])
def test_gitea_down_or_odd_makes_only_its_two_lines_unknown(call, paths, incidents):
    lines = dr.build(NOW, paths, call, incidents)[1]
    assert lines[3:5] == ["PRs sent back or parked now: unknown.", "Main red: unknown."]
    assert lines[1] == "PRs merged: 2."


def test_gitea_client_gets_a_short_timeout(monkeypatch):
    seen = []
    fake = type(sys)("import_bundles")
    fake.call = lambda method, path, body=None, timeout=60: seen.append(timeout) or []
    monkeypatch.setitem(sys.modules, "import_bundles", fake)
    dr.gitea_call()("GET", "/pulls")
    assert seen == [dr.GITEA_TIMEOUT] == [5]


def test_titles_and_odd_check_names_never_go_out(paths, incidents):
    tickets = [red(92, "rm -rf C:\\secret stuff that is very long indeed / x", mel(4, 9), closed=False),
               {"number": 93, "title": "Feature: a private title", "created_at": iso(mel(4, 9)), "state": "open"}]
    text = dr.render(dr.build(NOW, paths, Gitea(tickets=tickets), incidents)[1])
    assert "a check #92 still red" in text
    assert "secret" not in text and "private" not in text and "#93" not in text


def test_red_guard_needing_dilshan_is_an_issue(paths, incidents):
    paths["guards"].write_text(json.dumps({"epoch": NOW - 60, "rows": [{"name": "Speed", "state": "alert"}]}),
                               encoding="utf-8")
    lines = dr.build(NOW, paths, Gitea(), incidents)[1]
    assert lines[-1].startswith("Issue: Guards red: Speed.") and lines[-1].endswith("needs Dilshan.")


def test_unreadable_incidents_folder_says_repeats_unknown(paths, tmp_path):
    lines = dr.build(NOW, paths, Gitea(), tmp_path / "missing")[1]
    assert lines[-1] == "Issue: Repeats: unknown."


def test_missing_stuck_alert_blanks_only_its_line(paths, incidents, monkeypatch):
    monkeypatch.setitem(sys.modules, "stuck_alert", None)  # not copied to the office PC: the import fails
    lines = dr.build(NOW, paths, Gitea(), incidents)[1]
    assert lines[3:5] == ["PRs sent back or parked now: unknown.", "Main red: no breaks."]


def test_gitea_title_matches_main_red_watch():
    """A changed main_red_watch title would make every break "no breaks" (a wrong 0), so keep the copy in step."""
    from scripts import main_red_watch_rules

    assert dr.daily_report_gitea.TITLE == main_red_watch_rules.TITLE
    assert dr.daily_report_counts.FRESH == ds.HISTORY_FRESH

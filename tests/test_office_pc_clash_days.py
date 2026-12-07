"""Clashes per day (#1934): fake logs in tmp_path, fake clocks, fake state. No Gitea, no git, no network."""

import datetime as dt
import importlib.util
import pathlib
import sys
import types
from zoneinfo import ZoneInfo

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"


def load(name):
    spec = importlib.util.spec_from_file_location(name, OFFICE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cd = load("clash_days")
NOW = dt.datetime(2026, 12, 1, 12, 0, tzinfo=ZoneInfo("Australia/Melbourne")).timestamp()  # Tue 1 Dec, midday
DROP = "01 Dec 11:50 #{} has a real conflict: ready-to-merge taken off, the conflict fixer has it\n"
REAL = "01 Dec 11:52 #{} real conflict in README.md: needs the builder\n"
OWN = "01 Dec 11:53 #{} own change clashes with main in arvex/a.py: needs the builder\n"


class Office:
    """The Delivery Lead's log and the merge helper's log, and one round of the counter at a time."""

    def __init__(self, tmp_path):
        self.lead, self.helper, self.logs, self.state = tmp_path / "lead.log", tmp_path / "helper.log", [], {}
        self.lead.write_text("01 Dec 08:00 nothing approved to merge; 0 clash with main\n", encoding="utf-8")
        self.helper.write_text(REAL.format(123456), encoding="utf-8")  # before the counter's first round: not counted
        assert self.round() == []

    def add(self, path, text):
        with path.open("a", encoding="utf-8") as f:
            f.write(text)

    def round(self, now=NOW):
        return cd.check(self.lead, self.logs.append, self.state, self.helper, now)


def test_the_first_round_starts_at_the_end_and_marks_today_as_counted(tmp_path):
    office = Office(tmp_path)
    assert office.state["clash_days"] == {"2026-12-01": []} and office.logs == []
    assert cd.row(office.state, NOW)["detail"] == "Clashes: today 0 · last 7 days – – – – – – – · goal not met"


def test_the_first_clash_of_the_day_is_counted_and_logged(tmp_path):
    office = Office(tmp_path)
    office.add(office.lead, DROP.format(2140))
    assert office.round() == ["2140"]
    assert office.logs == ["clash today #2140 (1 today)"]
    assert office.state["clash_days"]["2026-12-01"] == ["2140"]


def test_the_same_pr_counts_once_a_day_across_both_logs_and_rounds(tmp_path):
    office = Office(tmp_path)
    office.add(office.lead, DROP.format(7))
    office.add(office.helper, REAL.format(7) + OWN.format(8))
    assert office.round() == ["7", "8"]
    office.add(office.helper, OWN.format(7))
    assert office.round() == []
    assert office.state["clash_days"]["2026-12-01"] == ["7", "8"]
    assert office.logs == ["clash today #7 (1 today)", "clash today #8 (2 today)"]


def test_other_helper_lines_are_not_clashes(tmp_path):
    office = Office(tmp_path)
    office.add(office.helper, "01 Dec 11:54 #9 replay stopped: error\n"
                              "01 Dec 11:55 #9 caught up with main abc: x -> y; patches changed, needs a diff-only "
                              "re-review\n01 Dec 11:56 #9 caught up with main abc by a clean merge\n")
    office.add(office.lead, "01 Dec 11:57 clash today #9 (1 today)\n")  # its own line never counts again
    assert office.round() == [] and office.state["clash_days"]["2026-12-01"] == []


def test_a_new_day_starts_at_zero_and_a_late_line_counts_on_its_own_date(tmp_path):
    office = Office(tmp_path)
    office.add(office.lead, DROP.format(5))
    office.round()
    tomorrow = NOW + 86400
    office.add(office.helper, "01 Dec 23:58 #6 real conflict in x.py: needs the builder\n")  # read after midnight
    assert office.round(tomorrow) == ["6"]
    assert office.state["clash_days"] == {"2026-12-01": ["5", "6"], "2026-12-02": []}
    assert office.logs[-1] == "clash on 2026-12-01 #6 (2 that day)"
    assert cd.row(office.state, tomorrow)["detail"].startswith("Clashes: today 0 · last 7 days – – – – – – 2 ·")


def test_a_december_line_read_in_january_is_last_year():
    assert cd.day_of("31 Dec 23:59 #1 has a real conflict:", dt.date(2027, 1, 1)) == dt.date(2026, 12, 31)
    assert cd.day_of("no stamp #1 has a real conflict:", dt.date(2027, 1, 1)) == dt.date(2027, 1, 1)


def test_only_the_last_14_days_are_kept(tmp_path):
    office = Office(tmp_path)
    office.state["clash_days"] = {f"2026-11-{d:02d}": ["1"] for d in range(1, 31)}
    office.round()
    kept = sorted(office.state["clash_days"])
    assert len(kept) == 14 and kept[0] == "2026-11-18" and kept[-1] == "2026-12-01"


def test_a_rotated_log_is_read_from_the_start_and_a_half_written_line_waits(tmp_path):
    office = Office(tmp_path)
    office.helper.write_text(REAL.format(3), encoding="utf-8")  # shorter than before: a new file
    office.add(office.lead, "01 Dec 11:59 #4 has a real")
    assert office.round() == ["3"]
    office.add(office.lead, " conflict: ready-to-merge taken off\n")
    assert office.round() == ["4"]


def test_a_failed_read_of_one_log_moves_neither_offset(tmp_path):
    office = Office(tmp_path)
    office.add(office.lead, DROP.format(21))
    office.helper.unlink()
    office.helper.mkdir()  # stat works, open fails: like a locked file on Windows
    with pytest.raises(OSError):  # guard() logs "clash count skipped"
        office.round()
    office.helper.rmdir()
    office.helper.write_text("", encoding="utf-8")
    assert office.round() == ["21"]


@pytest.mark.parametrize("cut", [13, 0])  # just after line 30's stamp, or exactly at its start
def test_a_log_past_the_read_cap_drops_the_cut_line_and_says_so(tmp_path, monkeypatch, cut):
    office = Office(tmp_path)
    old = "30 Nov 23:59 #30 real conflict in a.md: needs the builder\n"
    monkeypatch.setattr(cd, "READ_CAP", len(old) - cut + len(REAL.format(31)))
    with office.helper.open("ab") as f:  # bytes, so Windows keeps "\n" and the cap lands where the test says
        f.write(("01 Dec 11:00 filler\n" + old + REAL.format(31)).encode())
    assert office.round() == (["31"] if cut else ["30", "31"])
    assert office.logs[0] == "clash count: read only the last 2 MB of helper log"
    assert office.logs[-1] == "clash today #31 (1 today)"


def test_a_missing_log_has_no_lines_and_the_other_still_counts(tmp_path):
    office = Office(tmp_path)
    office.helper.unlink()
    office.add(office.lead, DROP.format(11))
    assert office.round() == ["11"]


def week_state(counts):
    days = {}
    for back, count in zip(range(7, 0, -1), counts, strict=True):
        if count is not None:
            days[(dt.date(2026, 12, 1) - dt.timedelta(days=back)).isoformat()] = [str(n) for n in range(count)]
    days["2026-12-01"] = ["1", "2", "3"]  # today is not part of the 7 days
    return {"clash_days": days}


def test_goal_met_when_each_of_the_last_7_days_has_1_or_fewer():
    row = cd.row(week_state([0, 1, 1, 0, 0, 1, 0]), NOW)
    assert row == {"name": "PR clashes", "state": "info",
                   "detail": "Clashes: today 3 · last 7 days 0 1 1 0 0 1 0 · goal met"}


def test_goal_not_met_when_a_day_has_2():
    assert cd.row(week_state([0, 1, 2, 0, 0, 1, 0]), NOW)["detail"].endswith("0 1 2 0 0 1 0 · goal not met")


def test_a_missing_day_shows_a_dash_and_is_not_met():
    assert cd.row(week_state([0, 0, None, 0, 0, 0, 0]), NOW)["detail"].endswith("0 0 – 0 0 0 0 · goal not met")


def test_the_health_page_shows_the_row_and_marks_a_skipped_count(monkeypatch):
    monkeypatch.syspath_prepend(str(OFFICE))
    gs = load("guard_status")
    rows = {r["name"]: r for r in gs.rows(week_state([1] * 7), [], NOW)}
    assert rows["PR clashes"]["detail"] == "Clashes: today 3 · last 7 days 1 1 1 1 1 1 1 · goal met"
    skipped = {r["name"]: r for r in gs.rows({}, ["clash count skipped: OSError"], NOW)}
    assert skipped["PR clashes"]["state"] == "skipped"


def test_the_delivery_lead_runs_the_count_on_its_own_log_each_round(monkeypatch):
    seen = []
    quiet = types.SimpleNamespace(check=lambda *a, **k: None, run=lambda *a, **k: None)
    for name in ("burn_guard", "model_guard", "runner_guard", "auto_bug_tickets", "promise_guard", "claude_app_guard",
                 "idle_guard", "ci_retry", "nightly_guard", "digest_guard", "red_tickets", "milestone_guard",
                 "clash_week", "usage_pacer_step"):
        monkeypatch.setitem(sys.modules, name, quiet)
    monkeypatch.setitem(sys.modules, "clash_days", types.SimpleNamespace(check=lambda *a: seen.append(a)))
    laps, state = [], {}
    dl = types.SimpleNamespace(audit_merged=lambda state, gitea: None, call=None, push=None, log=print, git=None,
                               files_of=None, LOG=pathlib.Path("lead.log"))
    load("lead_guards").after_merge(dl, state, [], laps.append, lambda name, step: (step(), laps.append(name)), None)
    assert seen == [(dl.LOG, print, state)] and laps[-1] == "clash count"

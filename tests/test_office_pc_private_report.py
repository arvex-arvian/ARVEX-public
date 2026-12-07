"""#1665 part 2 on DILSHAN's office tools: the runner guard skips `offline:PRIVATE` while PRIVATE's pause report is
fresh, and the health page shows PRIVATE's row. A small copy of Gitea's tables, the report in tmp, a fixed clock."""

import json
import sys
import time

import pytest

from arvex.watch import runner_report
from tests.test_office_pc_runner_guard import NOW, OFFICE_PC, keys, make_db, rg

sys.path.insert(0, str(OFFICE_PC))
import guard_rows  # noqa: E402
import guard_status  # noqa: E402

pr = sys.modules["private_report"]  # the copy runner_guard.py imported
OPEN = lambda m, p: [{"number": 1}]  # noqa: E731


@pytest.fixture(autouse=True)
def no_real_drain_marks(tmp_path, monkeypatch):
    monkeypatch.setattr(rg, "MODE_STATE", tmp_path / "no_light_mode_state.json")


def iso(epoch):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def report(minutes_old, state="paused", reason="in use", since=NOW - 1200, until=None):
    came = NOW - minutes_old * 60
    entry = {"state": state, "reason": reason, "since": iso(since), "at": iso(came),
             "until": iso(until if until is not None else came + 15 * 60)}
    pr.REPORT.parent.mkdir(parents=True, exist_ok=True)
    pr.REPORT.write_text(json.dumps({"v": 1, "runners": {"PRIVATE": entry}}), encoding="utf-8")


def runners(private_off_min, dilshan_off_min=0):
    return [(1, "DILSHAN-2", 0, NOW - dilshan_off_min * 60 - 30), (2, "PRIVATE", 0, NOW - private_off_min * 60)]


def test_private_offline_12_min_with_a_1_min_old_pause_report_is_not_offline(tmp_path):
    report(1)
    assert keys(rg.problems(OPEN, NOW, make_db(tmp_path, runners(12), []), paused=set())) == []


def test_private_offline_20_min_with_a_16_min_old_report_is_offline_as_before(tmp_path):
    report(16)
    assert keys(rg.problems(OPEN, NOW, make_db(tmp_path, runners(20), []), paused=set())) == ["offline:PRIVATE"]


@pytest.mark.parametrize("change", [{"state": "running", "reason": None}, {"until": NOW + 86400}, {"until": "soon"}])
def test_a_running_far_off_or_broken_report_hides_nothing(tmp_path, change):
    report(1)
    data = json.loads(pr.REPORT.read_text(encoding="utf-8"))
    data["runners"]["PRIVATE"].update({k: iso(v) if k == "until" and isinstance(v, int) else v
                                       for k, v in change.items()})
    pr.REPORT.write_text(json.dumps(data), encoding="utf-8")
    assert keys(rg.problems(OPEN, NOW, make_db(tmp_path, runners(12), []), paused=set())) == ["offline:PRIVATE"]


def test_dilshans_runner_is_still_offline_while_private_reports_a_pause(tmp_path):
    report(1)
    found = rg.problems(OPEN, NOW, make_db(tmp_path, runners(12, dilshan_off_min=12), []), paused=set())
    assert keys(found) == ["offline:DILSHAN-2"]


def test_no_report_file_keeps_todays_offline_alarms(tmp_path):
    assert keys(rg.problems(OPEN, NOW, make_db(tmp_path, runners(12, 12), []), paused=set())) == [
        "offline:DILSHAN-2", "offline:PRIVATE"]


def clock(epoch):
    return time.strftime("%I:%M%p", time.localtime(epoch)).lstrip("0").lower()


@pytest.mark.parametrize("state, reason, text", [
    ("running", None, "PRIVATE: running."),
    ("paused", "in use", f"PRIVATE: paused (in use) since {clock(NOW - 1200)}."),
    ("paused", "low memory", f"PRIVATE: paused (low memory) since {clock(NOW - 1200)}."),
    ("draining", "in use", f"PRIVATE: paused (in use) since {clock(NOW - 1200)}, running jobs finishing."),
    ("paused", "fallback",
     f"PRIVATE: restarting with fewer jobs at once (activity unknown) since {clock(NOW - 1200)}."),
])
def test_the_health_row_says_privates_state_reason_and_start(state, reason, text):
    report(1, state, reason)
    row = guard_rows.private_row(pr.load(), NOW)
    assert row == {"name": "Runner pause (PRIVATE)", "state": "ok", "detail": text}


def test_with_no_report_or_an_old_one_the_row_says_so():
    assert guard_rows.private_row(pr.load(), NOW)["detail"] == "PRIVATE: no pause report."
    report(16)
    assert guard_rows.private_row(pr.load(), NOW)["detail"].startswith("PRIVATE: no pause report for 15 minutes")


def test_the_health_page_has_the_row(tmp_path):
    report(1)
    out = tmp_path / "www"
    out.mkdir()
    guard_status.write({}, tmp_path / "lead.log", 0, out, NOW, tmp_path / "none.json", tmp_path / "none.json", 50.0,
                       tmp_path / "none.json", tmp_path / "none.json", tmp_path / "none.json", tmp_path / "none.json",
                       lambda: [], lambda: [])
    rows = {r["name"]: r for r in json.loads((out / "guards.json").read_text(encoding="utf-8"))["rows"]}
    assert rows["Runner pause (PRIVATE)"]["detail"].startswith("PRIVATE: paused (in use) since ")


def test_both_copies_count_a_report_for_the_same_time():
    assert pr.FRESH == runner_report.FRESH.total_seconds()

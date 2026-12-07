"""The health report's "Release overdue" line (#991): counted from when the weekly release became due (#2298)."""

import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from scripts import office_health
from scripts.office_health import PrState, release_overdue, signal_key
from scripts.office_health_rules import RELEASE_OVERDUE_AFTER

OPENS = datetime(2026, 11, 29, 23, 0, tzinfo=timezone.utc)  # Monday 30 Nov, 10am in Melbourne
NOW = OPENS + timedelta(hours=20)
OLD = OPENS - timedelta(days=7)  # last Monday's release
FAILED = {"status": "completed", "conclusion": "failure", "url": "https://x/runs/8"}


def stamp(when):
    return when.isoformat().replace("+00:00", "Z")


def test_release_overdue_says_why_and_stays_quiet_while_a_release_moves():
    stuck = PrState(950, "Release 0.0.16", reasons=["merge conflict"])

    [line] = release_overdue("v0.0.15", OLD, OPENS, stuck, FAILED, NOW)
    assert "v0.0.15" in line and "due for 20.0 h" in line and "#950 is stuck: merge conflict" in line
    assert signal_key(line) == "release overdue"
    assert "failed (https://x/runs/8)" in release_overdue("v0.0.15", OLD, OPENS, None, FAILED, NOW)[0]
    assert "no Release run found" in release_overdue("v0.0.15", OLD, OPENS, None, None, NOW)[0]

    # Nothing due, a recent release, a run going, or a healthy release PR: all quiet.
    assert release_overdue("v0.0.15", OLD, None, None, FAILED, NOW) == []
    assert release_overdue("v0.0.15", NOW - timedelta(hours=2), OPENS, None, FAILED, NOW) == []
    assert release_overdue("v0.0.15", OLD, OPENS, None, {"status": "in_progress"}, NOW) == []
    assert release_overdue("v0.0.15", OLD, OPENS, PrState(950, "Release 0.0.16"), FAILED, NOW) == []


def test_monday_quiet_hours_raise_no_alarm_before_the_release_tick_can_start():
    # Quiet hours (weekdays 9am-5pm Melbourne) hold the Monday release until 5pm, 7 hours after it became due.
    assert RELEASE_OVERDUE_AFTER > timedelta(hours=7)
    assert release_overdue("v0.0.15", OLD, OPENS, None, None, OPENS + timedelta(hours=7, minutes=15)) == []
    assert release_overdue("v0.0.15", OLD, OPENS, None, None, OPENS + RELEASE_OVERDUE_AFTER + timedelta(minutes=1))


def nightly(conclusion, finished):
    return {"status": "completed", "conclusion": conclusion, "event": "schedule", "headSha": "b" * 40,
            "updatedAt": stamp(finished)}


def fake_gh(runs, ahead=3, fail=None, published=OLD):
    def gh(*args):
        if args[0] == fail or (fail == "nightly" and "ci.yml" in args):
            raise subprocess.CalledProcessError(1, "gh", stderr="HTTP 502")
        if args[:2] == ("release", "list"):
            return json.dumps([{"tagName": "v0.0.15", "publishedAt": stamp(published)}])
        if args[0] == "api":
            assert args[1] == "repos/o/r/compare/v0.0.15...main" and args[3] == ".total_commits"
            return f"{ahead}\n"
        if args[:2] == ("run", "list") and "ci.yml" in args:
            assert "schedule" in args
            return json.dumps(runs)
        if args[:2] == ("run", "list"):
            assert "release.yml" in args
            return json.dumps([FAILED])
        raise AssertionError(args)
    return gh


def test_release_check_fires_counting_from_monday_10am(monkeypatch):
    monkeypatch.setattr(office_health, "gh", fake_gh([nightly("success", OPENS - timedelta(hours=9))]))
    [line] = office_health.release_check("o/r", [], [], NOW)
    assert line.startswith("Release overdue: ") and "due for 20.0 h" in line and "failed (https://x/runs/8)" in line


def test_release_check_counts_from_the_clean_nightly_after_a_red_one(monkeypatch):
    wednesday = OPENS + timedelta(days=1, hours=15)
    runs = [nightly("success", wednesday), nightly("failure", OPENS - timedelta(hours=9))]
    monkeypatch.setattr(office_health, "gh", fake_gh(runs))
    assert office_health.release_check("o/r", [], [], wednesday + timedelta(hours=8)) == []
    [line] = office_health.release_check("o/r", [], [], wednesday + timedelta(hours=10))
    assert "due for 10.0 h" in line


@pytest.mark.parametrize("runs, ahead, published", [
    ([nightly("failure", OPENS - timedelta(hours=9))], 3, OLD),  # a red nightly: its ticket is fixed first
    ([], 3, OLD),  # no nightly yet
    ([nightly("success", OPENS - timedelta(hours=9))], 0, OLD),  # a week with no merges
    ([nightly("success", OPENS - timedelta(hours=9))], 3, OPENS + timedelta(hours=7)),  # this week's is out
])
def test_release_check_stays_quiet_when_no_release_is_due(monkeypatch, runs, ahead, published):
    monkeypatch.setattr(office_health, "gh", fake_gh(runs, ahead, published=published))
    assert office_health.release_check("o/r", [], [], NOW) == []


@pytest.mark.parametrize("fail", ["api", "nightly", "release"])
def test_release_check_skips_and_says_why_when_a_read_fails(monkeypatch, capsys, fail):
    monkeypatch.setattr(office_health, "gh", fake_gh([nightly("success", OPENS)], fail=fail))
    assert office_health.release_check("o/r", [], [], NOW) == []
    assert "Could not check the releases" in capsys.readouterr().err


@pytest.mark.parametrize("answer", ["", "lots"])
def test_release_check_skips_an_unreadable_commit_count(monkeypatch, capsys, answer):
    gh = fake_gh([nightly("success", OPENS)])
    monkeypatch.setattr(office_health, "gh", lambda *a: answer if a[0] == "api" else gh(*a))
    assert office_health.release_check("o/r", [], [], NOW) == []
    assert "Could not check the releases" in capsys.readouterr().err

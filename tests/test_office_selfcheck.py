"""The office self-check (#1246): the four checks. Fakes live in office_selfcheck_helpers.py; the reads, one whole
run and the helper, runner, backup and clash checks have their own files (#1634)."""

import json
import re
from datetime import timedelta
from pathlib import Path

import pytest

from arvex.watch.office_checks import UNKNOWN, Problem
from arvex.watch.office_state import TELL_ONCE, decide_recovering, fresh_alarm_state, load_alarm_state
from arvex.watch.self_checks import (
    OFF_ON_PURPOSE,
    SELF_IDS,
    TIMERS,
    PrCi,
    Uploads,
    run_self_checks,
    self_text,
)

# test_copy_behind.py imports NOW, iso, snapshot and world from here
from .office_selfcheck_helpers import NOW, iso, problems, snapshot, world  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


def test_a_healthy_office_has_no_problems():
    assert problems(run_self_checks(snapshot(), NOW)) == []


def test_any_state_but_active_is_a_disabled_workflow():
    results = run_self_checks(snapshot(workflows={"ci.yml": "active", "release.yml": "disabled_manually"}), NOW)
    assert problems(results) == ["workflow_disabled:release.yml"]
    assert results["workflow_disabled:release.yml"].urgent


def test_off_on_purpose_is_empty_and_is_honoured(monkeypatch):
    assert OFF_ON_PURPOSE == frozenset()  # Dilshan, 5 Nov: "We need to turn on every workflow" (#1245)
    monkeypatch.setattr("arvex.watch.self_checks.OFF_ON_PURPOSE", frozenset({"labels.yml"}))
    assert problems(run_self_checks(snapshot(workflows={"labels.yml": "disabled_manually"}), NOW)) == []


@pytest.mark.parametrize(("hours", "told"), [(5.9, False), (6, True)])
def test_a_pr_with_no_ci_trips_at_six_hours(hours, told):
    pr = PrCi(1148, False, NOW - timedelta(hours=hours))
    assert problems(run_self_checks(snapshot(prs=(pr,)), NOW)) == (["pr_no_ci:1148"] if told else [])


def test_a_pr_with_ci_or_unread_ci_is_no_problem():
    results = run_self_checks(snapshot(prs=(PrCi(1, True), PrCi(2, None), PrCi(3, False, None))), NOW)
    assert problems(results) == []
    assert results["pr_no_ci:1"] is None and results["pr_no_ci:2"] is UNKNOWN and results["pr_no_ci:3"] is UNKNOWN


@pytest.mark.parametrize(("hours", "due", "told"), [(25, True, True), (23, True, False), (25, False, False)])
def test_release_is_told_only_when_due_and_a_day_old(hours, due, told):
    s = snapshot(release_at=NOW - timedelta(hours=hours), release_due=due)
    assert problems(run_self_checks(s, NOW)) == (["release_overdue"] if told else [])


@pytest.mark.parametrize(("finished", "told"), [(23, False), (24, True)])
def test_release_is_late_only_a_day_after_the_feature_finished(finished, told):
    s = snapshot(release_at=NOW - timedelta(days=30), release_due=True, release_due_at=NOW - timedelta(hours=finished))
    assert problems(run_self_checks(s, NOW)) == (["release_overdue"] if told else [])


def test_release_unknown_when_it_cant_be_read():
    assert run_self_checks(snapshot(release_at=None), NOW)["release_overdue"] is UNKNOWN
    old = snapshot(release_at=NOW - timedelta(days=2), release_due=None)
    assert run_self_checks(old, NOW)["release_overdue"] is UNKNOWN


@pytest.mark.parametrize(("name", "minutes", "late"), [
    ("office-ci.yml", 89, False), ("office-ci.yml", 90, True), ("office-release.yml", 44, False),
    ("office-release.yml", 45, True)])
def test_a_timer_is_late_after_three_intervals(name, minutes, late):
    s = snapshot(last_run={**{n: NOW for n in TIMERS}, name: NOW - timedelta(minutes=minutes)})
    assert problems(run_self_checks(s, NOW)) == ([f"timer_late:{name}"] if late else [])


def test_a_timer_that_never_ran_is_late_and_an_unread_one_is_unknown():
    results = run_self_checks(snapshot(last_run={"office-ci.yml": None}), NOW)
    assert problems(results) == ["timer_late:office-ci.yml"]
    assert results["timer_late:office-automerge.yml"] is UNKNOWN


def test_a_disabled_timer_is_told_as_disabled_only():
    s = snapshot(workflows={"office-ci.yml": "disabled_manually"},
                 last_run={**{n: NOW for n in TIMERS}, "office-ci.yml": NOW - timedelta(days=7)})
    assert problems(run_self_checks(s, NOW)) == ["workflow_disabled:office-ci.yml"]


def test_timers_match_the_cron_lines():
    for name, minutes in TIMERS.items():
        text = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
        cron = re.search(r'cron: "(\S+) \* \* \* \*"', text).group(1)
        marks = sorted(int(m) for m in cron.split(",")) if "/" not in cron else list(range(0, 60, int(cron[2:])))
        gaps = {b - a for a, b in zip(marks, [*marks[1:], marks[0] + 60], strict=True)}
        assert gaps == {minutes}, name


def test_a_problem_on_something_gone_clears_but_not_when_the_part_is_unread():
    known = ["pr_no_ci:7", "workflow_disabled:old.yml"]
    results = run_self_checks(snapshot(), NOW, known)
    assert results["pr_no_ci:7"] is None and results["workflow_disabled:old.yml"] is None
    results = run_self_checks(snapshot(workflows=None, prs=None), NOW, known)
    assert results["pr_no_ci:7"] is UNKNOWN and results["workflow_disabled:old.yml"] is UNKNOWN


def test_the_push_says_each_kind_once_and_caps_the_names():
    told = [Problem(f"pr_no_ci:{n}", False, 9) for n in range(1, 10)]
    text = self_text([Problem("workflow_disabled:release.yml", True, 0), *told, Problem("release_overdue", False, 72)],
                     ["timer_late:office-ci.yml", "release_overdue"])
    assert "switched off: release.yml." in text and "and 3 more" in text and "due for 3 days" in text
    assert "timers running again: office-ci.yml." in text and "the release is out" in text


def test_only_well_formed_ids_load_from_the_state_file(tmp_path):
    path = tmp_path / "s.json"
    good = fresh_alarm_state() | {"problems": {"pr_no_ci:12": {"since": iso(NOW), "told": None}}}
    path.write_text(json.dumps(good))
    assert load_alarm_state(path, SELF_IDS)["problems"] == good["problems"]
    bad = {"pr_no_ci:a title": good["problems"]["pr_no_ci:12"]}
    path.write_text(json.dumps(fresh_alarm_state() | {"problems": bad}))
    assert load_alarm_state(path, SELF_IDS)["problems"] == {}


def test_tell_once_does_not_repeat_but_the_default_does():
    state, problem = fresh_alarm_state(), Problem("pr_no_ci:1", False, 7)
    tell, _, state = decide_recovering({problem.id: problem}, state, "all", NOW, False, recover=True,
                                       repeat_after=TELL_ONCE)
    assert tell == [problem]
    later = NOW + timedelta(days=3)
    assert decide_recovering({problem.id: problem}, state, "all", later, False, recover=True,
                             repeat_after=TELL_ONCE)[0] == []
    assert decide_recovering({problem.id: problem}, state, "all", later, False, recover=True)[0] == [problem]


def _uploads(*hours_ago, saved=()):
    return Uploads(tuple((str(100 + i), "qa-tester", NOW - timedelta(hours=h)) for i, h in enumerate(hours_ago)),
                   frozenset((run, "qa-tester") for run in saved), NOW)


def test_runs_that_logged_a_cost_but_saved_no_artifact_are_counted():  # #1303
    results = run_self_checks(snapshot(uploads=_uploads(1, 5, 23.9, saved={"101"})), NOW)
    assert problems(results) == ["upload_failed"] and results["upload_failed"].count == 2
    assert not results["upload_failed"].urgent and "upload_failed" in SELF_IDS


def test_every_artifact_saved_or_only_old_misses_is_no_upload_problem():
    assert run_self_checks(snapshot(uploads=_uploads(1, 2, saved={"100", "101"})), NOW)["upload_failed"] is None
    assert run_self_checks(snapshot(uploads=_uploads(24.1, 48)), NOW)["upload_failed"] is None


def test_unread_uploads_are_unknown_never_fine():
    assert run_self_checks(snapshot(), NOW)["upload_failed"] is UNKNOWN


def test_the_upload_push_and_its_recovery():
    text = self_text([Problem("upload_failed", False, 3)], [])
    assert "3 office runs in the last 24 hours saved no cost artifact" in text
    assert "no office run in the last day is missing its cost artifact" in self_text([], ["upload_failed"])

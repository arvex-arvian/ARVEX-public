"""The merge helper's stopped-loop check (helper_down), with a fake PC whose heartbeat file can stop."""

from datetime import timedelta

import pytest

from arvex.notify import Urgency
from arvex.watch.office_checks import UNKNOWN, Problem
from arvex.watch.self_checks import SELF_IDS, run_self_checks, self_text

from .office_selfcheck_helpers import GREEN, NOW, SHA, ago, approved, pc, problems, snapshot  # noqa: F401


@pytest.mark.parametrize("minutes, told", [(14, False), (15, True), (600, True)])
def test_the_helper_is_down_from_fifteen_minutes_without_a_loop(minutes, told):
    results = run_self_checks(snapshot(helper_beat_at=ago(minutes)), NOW)
    assert problems(results) == (["helper_down"] if told else [])


def test_a_missing_heartbeat_is_unknown_not_a_problem():
    assert run_self_checks(snapshot(), NOW)["helper_down"] is UNKNOWN


def test_helper_down_is_urgent_and_counts_the_minutes():
    assert run_self_checks(snapshot(helper_beat_at=ago(40)), NOW)["helper_down"] == Problem("helper_down", True, 40)


def test_helper_down_says_it_better_than_a_quiet_log():
    results = run_self_checks(snapshot(helper_beat_at=ago(60), helper_log_at=ago(60), prs=(approved(),)), NOW)
    assert problems(results) == ["helper_down"] and results["helper_quiet"] is UNKNOWN


def test_the_helper_down_id_may_be_saved():
    assert "helper_down" in SELF_IDS


def test_the_helper_down_push_says_so_and_says_when_it_is_back():
    assert "has stopped: no loop for 40 minutes" in self_text([Problem("helper_down", True, 40)], [])
    assert "merge helper is running again" in self_text([], ["helper_down"])


async def test_a_stopped_helper_is_told_with_an_unlabelled_pr_waiting(pc):  # noqa: F811
    """The case the log check can't see: the helper only adds ready-to-merge just before it merges, so while it is
    down an approved PR has no label, and its add file just sits there."""
    pc.gitea.prs = [(1286, SHA)]
    pc.gitea.ci_runs = {SHA: [GREEN]}
    pc.log_written(600)
    pc.beat_stopped(120)
    out = await pc.run()
    assert "helper_down" in out and "helper_quiet" not in out and len(pc.ntfy.sent) == 1
    assert pc.ntfy.sent[0][1] is Urgency.URGENT and "has stopped" in pc.pushes()[0]


async def test_a_stopped_helper_is_told_once_and_once_when_it_is_back(pc):  # noqa: F811
    pc.beat_stopped(120)
    await pc.run()
    pc.now += timedelta(hours=1)
    await pc.run()
    assert len(pc.ntfy.sent) == 1 and "helper_down" in pc.saved()["problems"]
    pc.beating = True
    pc.now += timedelta(hours=1)
    await pc.run()
    assert len(pc.ntfy.sent) == 2 and "merge helper is running again" in pc.pushes()[1]
    assert "helper_down" not in pc.saved()["problems"]


async def test_a_running_helper_with_nothing_to_do_is_fine(pc):  # noqa: F811
    pc.log_written(6000)  # its log hasn't moved for days: it has had nothing to log
    assert "helper_down" not in await pc.run() and pc.ntfy.sent == []


async def test_a_heartbeat_file_that_vanishes_clears_nothing(pc):  # noqa: F811
    pc.beat_stopped(120)
    await pc.run()
    pc.beat.unlink()
    pc.now += timedelta(hours=1)
    await pc.run()
    assert len(pc.ntfy.sent) == 1 and "helper_down" in pc.saved()["problems"]


async def test_a_fresh_heartbeat_with_a_ready_pr_sitting_there_is_the_quiet_alarm(pc):  # noqa: F811
    pc.gitea.prs = [(1286, SHA)]
    pc.gitea.ci_runs = {SHA: [GREEN]}
    pc.gitea.approved = {1286}
    pc.log_written(600)
    out = await pc.run()
    assert "helper_quiet" in out and "helper_down" not in out and "merge_watch" in pc.pushes()[0]

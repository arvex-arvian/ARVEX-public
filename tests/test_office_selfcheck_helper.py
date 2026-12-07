"""The merge helper's quiet-log check (#1301), with a fake PC. When a PR counts as ready is in
test_office_selfcheck_helper_ready.py and the stopped loop in test_office_selfcheck_helper_down.py (#1634)."""

import json
from datetime import timedelta

import pytest

from arvex.notify import Urgency
from arvex.watch.office_checks import UNKNOWN, Problem
from arvex.watch.self_checks import SELF_IDS, PrCi, run_self_checks, self_text

from .office_selfcheck_helpers import NOW, SHA, ago, approved, iso, pc, problems, snapshot, world  # noqa: F401


@pytest.mark.parametrize("log_minutes, pr_minutes, told", [
    (29, 120, False),  # the helper logged recently
    (30, 120, True),  # quiet for the limit, and the PR has waited that long
    (600, 29, False),  # a quiet night, then a PR ready a moment ago: the helper hasn't had its chance yet
    (600, 30, True),
])
def test_the_helper_is_quiet_only_with_a_ready_pr_that_has_waited(log_minutes, pr_minutes, told):
    s = snapshot(helper_log_at=ago(log_minutes), prs=(approved(pr_minutes),))
    assert problems(run_self_checks(s, NOW)) == (["helper_quiet"] if told else [])


def test_a_quiet_helper_with_nothing_approved_is_fine():
    results = run_self_checks(snapshot(helper_log_at=ago(600), prs=(PrCi(1286, True),)), NOW)
    assert results["helper_quiet"] is None


def test_a_missing_helper_log_is_unknown_not_a_problem():
    assert run_self_checks(snapshot(prs=(approved(),)), NOW)["helper_quiet"] is UNKNOWN


def test_a_quiet_helper_with_unread_prs_is_unknown_but_a_fresh_log_needs_no_prs():
    assert run_self_checks(snapshot(helper_log_at=ago(600), prs=None), NOW)["helper_quiet"] is UNKNOWN
    assert run_self_checks(snapshot(helper_log_at=ago(1), prs=None), NOW)["helper_quiet"] is None


def test_a_quiet_helper_with_an_unread_pr_and_none_ready_is_unknown():
    results = run_self_checks(snapshot(helper_log_at=ago(600), prs=(PrCi(1, None),)), NOW)
    assert results["helper_quiet"] is UNKNOWN


def test_the_helper_problem_is_urgent_and_counts_the_prs():
    results = run_self_checks(snapshot(helper_log_at=ago(60), prs=(approved(), approved(), PrCi(2, True))), NOW)
    assert results["helper_quiet"] == Problem("helper_quiet", True, 2)


def test_the_runners_are_no_longer_the_self_checks():  # #1378: the local check watches them every five minutes
    results = run_self_checks(snapshot(), NOW, ["runner_unseen:PRIVATE"])
    assert not [cid for cid, r in results.items() if cid.startswith("runner_unseen:") and r is not None]


def test_the_new_ids_are_ones_the_saved_state_may_hold():
    # runner_unseen still loads, so an old state file isn't thrown away and its runner ids can be dropped quietly
    assert "helper_quiet" in SELF_IDS and "runner_unseen:DILSHAN-2" in SELF_IDS
    assert "runner_unseen:has space" not in SELF_IDS and "runner_unseen:" not in SELF_IDS


def test_the_push_says_what_is_wrong_and_what_came_back():
    text = self_text([Problem("helper_quiet", True, 1)], ["helper_quiet"])
    assert "quiet with 1 green approved PR waiting" in text and "merge helper is logging again" in text
    assert "2 green approved PRs" in self_text([Problem("helper_quiet", True, 2)], [])


async def test_a_helper_that_stops_is_told_once_and_once_when_it_is_back(pc):  # noqa: F811
    pc.gitea.prs = [(1286, SHA)]
    pc.gitea.ci_runs[SHA] = ["success"]
    pc.gitea.approved = {1286}
    assert await pc.run() and pc.ntfy.sent == []  # alive

    pc.now += timedelta(hours=2)
    out = await pc.run()  # the log didn't move for two hours: an old state file must keep the id
    assert "helper_quiet" in out
    assert len(pc.ntfy.sent) == 1 and pc.ntfy.sent[0][1] is Urgency.URGENT
    assert set(pc.saved()["problems"]) == {"helper_quiet"}

    await pc.run(hours=1)  # the file is reloaded here: an id it refused would be told again
    assert len(pc.ntfy.sent) == 1

    pc.now += timedelta(hours=1)
    pc.log_written(0)
    await pc.run()
    assert len(pc.ntfy.sent) == 2 and "Back to normal" in pc.pushes()[1]
    assert pc.saved()["problems"] == {}


async def test_runner_ids_in_an_old_state_file_are_dropped_without_a_back_to_normal(pc):  # noqa: F811  # #1378
    old = {"v": 1, "last_run": None, "cooldown": {"runner_unseen:PRIVATE": iso(NOW)},
           "problems": {"runner_unseen:DILSHAN-2": {"since": iso(NOW), "told": iso(NOW)}}}
    pc.state_path.write_text(json.dumps(old))
    out = await pc.run()
    assert "back to normal: none" in out and pc.ntfy.sent == []
    assert pc.saved()["problems"] == {} and pc.saved()["cooldown"] == {}


async def test_the_helper_clears_when_the_approved_pr_has_gone(pc):  # noqa: F811
    pc.gitea.prs = [(1286, SHA)]
    pc.gitea.ci_runs[SHA] = ["success"]
    pc.gitea.approved = {1286}
    pc.log_written(120)
    await pc.run()
    assert "helper_quiet" in pc.saved()["problems"]
    pc.gitea.prs = []
    await pc.run(hours=1)
    assert "helper_quiet" not in pc.saved()["problems"] and "no PR is ready" in pc.pushes()[-1]


async def test_a_pc_without_the_files_reads_unknown_and_says_so(world, tmp_path):  # noqa: F811
    missing = tmp_path / "missing"
    out = await world.run(helper_log=missing / "auto-merge2.log", helper_beat=missing / "live_plan.json")
    assert "helper unknown" in out and "problems: none" in out and world.ntfy.sent == []


async def test_files_that_vanish_clear_nothing(pc):  # noqa: F811
    pc.gitea.prs = [(1286, SHA)]
    pc.gitea.ci_runs[SHA] = ["success"]
    pc.gitea.approved = {1286}
    pc.log_written(120)
    await pc.run()
    assert len(pc.ntfy.sent) == 1
    pc.helper_log.unlink()
    await pc.run(hours=1)
    assert len(pc.ntfy.sent) == 1 and set(pc.saved()["problems"]) == {"helper_quiet"}


async def test_the_self_check_still_only_reads_gitea(pc):  # noqa: F811
    await pc.run()
    assert {method for method, _, _ in pc.gitea.calls} == {"GET"}

"""The merge queue's guard (#1476, #1634): a pile of clashing PRs, and a clash the fixer never touched."""

from datetime import timedelta

import pytest

from arvex.watch.gitea import GiteaError
from arvex.watch.office_checks import UNKNOWN, Problem
from arvex.watch.office_read import read_self
from arvex.watch.self_checks import SELF_IDS, TIMERS, PrCi, run_self_checks, self_text

from .office_selfcheck_helpers import NOW, SHA, FakeGitea, ago, iso, problems, snapshot


def clashing(number, minutes=10):
    return PrCi(number, True, clash=True, clash_since=ago(minutes))


@pytest.mark.parametrize("count, told", [(5, False), (6, True)])
def test_the_clash_pile_is_told_at_six_not_five(count, told):
    results = run_self_checks(snapshot(prs=tuple(clashing(n) for n in range(1, count + 1))), NOW)
    assert (results["clash_pile"] == Problem("clash_pile", True, 6)) if told else results["clash_pile"] is None


def test_the_long_standing_clash_is_left_out_of_the_pile_as_in_the_office_checks():
    prs = (*(clashing(n) for n in range(1, 6)), clashing(883))
    assert run_self_checks(snapshot(prs=prs), NOW)["clash_pile"] is None


@pytest.mark.parametrize("minutes, told", [(60, False), (119, False), (120, True), (600, True)])
def test_a_clash_with_no_fixer_run_is_told_after_two_hours_not_one(minutes, told):
    fixer = {n: NOW for n in TIMERS} | {"office-conflicts.yml": ago(minutes + 5)}  # its last run was before the label
    results = run_self_checks(snapshot(prs=(clashing(1463, minutes),), last_run=fixer), NOW)
    assert [cid for cid in problems(results) if cid.startswith("clash")] == (["clash_stuck:1463"] if told else [])


def test_a_fixer_run_since_the_label_went_on_means_not_stuck():
    fixer = {n: NOW for n in TIMERS} | {"office-conflicts.yml": ago(30)}
    assert run_self_checks(snapshot(prs=(clashing(1463, 300),), last_run=fixer), NOW)["clash_stuck:1463"] is None


def test_a_fixer_that_never_ran_counts_as_no_run():
    fixer = {n: NOW for n in TIMERS} | {"office-conflicts.yml": None}
    results = run_self_checks(snapshot(prs=(clashing(1463, 300),), last_run=fixer), NOW)
    assert results["clash_stuck:1463"] == Problem("clash_stuck:1463", False, 5)


def test_an_unread_label_time_or_fixer_run_is_unknown_not_fine():
    unread = PrCi(1463, True, clash=True, clash_since=None)
    assert run_self_checks(snapshot(prs=(unread,)), NOW)["clash_stuck:1463"] is UNKNOWN
    no_fixer = {n: NOW for n in TIMERS if n != "office-conflicts.yml"}
    assert run_self_checks(snapshot(prs=(clashing(1463, 300),), last_run=no_fixer), NOW)["clash_stuck:1463"] is UNKNOWN
    results = run_self_checks(snapshot(prs=None), NOW, known=["clash_stuck:1463"])
    assert results["clash_stuck:1463"] is UNKNOWN and results["clash_pile"] is UNKNOWN


def test_a_clash_that_went_away_clears():
    results = run_self_checks(snapshot(prs=(PrCi(1463, True),)), NOW, known=["clash_stuck:1463"])
    assert results["clash_stuck:1463"] is None


def test_the_guard_ids_may_be_saved_and_the_push_says_what_to_do():
    assert "clash_pile" in SELF_IDS and "clash_stuck:1463" in SELF_IDS and "clash_stuck:x" not in SELF_IDS
    text = self_text([Problem("clash_pile", True, 7), Problem("clash_stuck:1463", False, 3)], [])
    assert "7 PRs clash with main" in text and "no conflict fixer run for over 2 hours, PRs: 1463" in text
    back = self_text([], ["clash_pile", "clash_stuck:1463"])
    assert "5 or fewer PRs clash" in back and "the clash is gone: 1463" in back


async def test_read_self_reads_when_the_clash_label_went_on():
    gitea = FakeGitea()
    gitea.prs = [(1463, SHA), (1464, "b" * 40)]
    gitea.ci_runs = {SHA: ["success"], "b" * 40: ["success"]}
    gitea.approved = {1463}
    gitea.extra_labels = ["merge-conflict"]
    def event(added, label, hours):
        return {"type": "label", "body": "1" if added else "", "label": {"name": label},
                "created_at": iso(NOW - timedelta(hours=hours))}
    gitea.timeline = {1463: [event(True, "merge-conflict", 9), event(False, "merge-conflict", 8),
                             event(True, "merge-conflict", 3), event(True, "ready-to-merge", 1)]}
    found = {p.number: p for p in (await read_self(gitea, NOW, lambda paths: False)).prs}
    assert found[1463].clash and found[1463].clash_since == NOW - timedelta(hours=3)
    assert not found[1464].clash and "/issues/1464/timeline" not in [c[1] for c in gitea.calls]


async def test_read_self_with_an_unreadable_timeline_leaves_the_label_time_unknown():
    gitea = FakeGitea()
    gitea.prs = [(1463, SHA)]
    gitea.ci_runs = {SHA: ["success"]}
    gitea.approved = {1463}
    gitea.extra_labels = ["merge-conflict"]
    gitea.broken = {"/issues/1463/timeline": GiteaError(500)}
    found = (await read_self(gitea, NOW, lambda paths: False)).prs
    assert found[0].clash and found[0].clash_since is None

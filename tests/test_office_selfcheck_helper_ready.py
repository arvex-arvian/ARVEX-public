"""When a PR is one the merge helper could merge (#1301): newest CI run green, labelled, on main, no clash."""

from datetime import timedelta

import pytest

from arvex.watch.gitea import GiteaError
from arvex.watch.office_read import read_self

from .office_selfcheck_helpers import (  # noqa: F401
    GREEN,
    NOW,
    OLD_GREEN,
    OLD_RED,
    QUEUED,
    RED,
    RUNNING,
    SHA,
    iso,
    pc,
    world,
)


@pytest.mark.parametrize("runs, ready", [
    ([GREEN], True),
    ([QUEUED], False),
    ([RUNNING], False),
    ([RED], False),
    ([{**GREEN, "conclusion": "cancelled"}], False),
    ([], False),
    ([QUEUED, OLD_GREEN], False),  # a new run on the same commit: wait for it
    ([RED, OLD_GREEN], False),
    ([GREEN, OLD_RED], True),  # a green re-run beats the red before it
    ([OLD_RED, GREEN], True),  # by id, not by place in the list
    ([{**GREEN, "conclusion": "skipped", "id": 12}, OLD_GREEN], True),  # skipped is no result
])
async def test_only_a_newest_ci_run_that_finished_green_makes_a_pr_ready(world, runs, ready):  # noqa: F811
    world.gitea.prs = [(1286, SHA)]
    world.gitea.ci_runs = {SHA: runs}
    world.gitea.approved = {1286}
    found = await read_self(world.gitea, NOW, lambda paths: False)
    assert (found.prs[0].merge_ready_at is not None) is ready


@pytest.mark.parametrize("label, runs, base", [
    ("CI queued", [QUEUED], "main"),
    ("CI running", [RUNNING], "main"),
    ("CI red", [RED], "main"),
    ("stacked PR, CI green", [GREEN], "office/1299-first-half"),
])
async def test_a_quiet_log_with_no_pr_the_helper_could_merge_is_no_alarm(pc, label, runs, base):  # noqa: F811
    pc.gitea.prs = [(1286, SHA)]
    pc.gitea.ci_runs = {SHA: runs}
    pc.gitea.approved = {1286}
    pc.gitea.bases = {1286: base}
    pc.log_written(600)
    out = await pc.run()
    assert "helper_quiet" not in out and pc.ntfy.sent == [] and "helper_quiet" not in pc.saved()["problems"]


async def test_a_quiet_log_with_a_green_approved_pr_on_main_is_the_alarm(pc):  # noqa: F811
    pc.gitea.prs = [(1286, SHA)]
    pc.gitea.ci_runs = {SHA: [GREEN]}
    pc.gitea.approved = {1286}
    pc.log_written(600)
    assert "helper_quiet" in await pc.run() and len(pc.ntfy.sent) == 1


async def test_a_pr_only_just_green_after_hours_approved_hasnt_waited_yet(pc):  # noqa: F811
    pc.gitea.prs = [(1286, SHA)]
    pc.gitea.ci_runs = {SHA: [{**GREEN, "completed_at": iso(NOW - timedelta(minutes=1))}]}
    pc.gitea.approved = {1286}  # labelled two hours ago
    pc.log_written(600)
    assert "helper_quiet" not in await pc.run() and pc.ntfy.sent == []


async def test_a_pr_approved_but_not_labelled_or_with_no_ci_is_not_ready(world):  # noqa: F811
    world.gitea.prs = [(1, SHA), (2, "b" * 40)]
    world.gitea.ci_runs = {SHA: [GREEN]}  # the second PR has no CI, so it takes the other way out
    world.gitea.approved = {2}
    found = await read_self(world.gitea, NOW, lambda paths: False)
    assert [p.merge_ready_at for p in found.prs] == [None, None]


async def test_a_green_approved_pr_on_main_is_ready_from_its_last_change(world):  # noqa: F811
    world.gitea.prs = [(1, SHA)]
    world.gitea.ci_runs = {SHA: [GREEN]}
    world.gitea.approved = {1}
    world.gitea.approved_minutes_ago = 45
    found = await read_self(world.gitea, NOW, lambda paths: False)
    assert found.prs[0].merge_ready_at == NOW - timedelta(minutes=45)  # later than CI, which finished 120 minutes ago


async def test_an_open_helper_problem_stays_open_while_ci_cant_be_read(pc):  # noqa: F811
    pc.gitea.prs = [(1286, SHA)]
    pc.gitea.ci_runs = {SHA: [GREEN]}
    pc.gitea.approved = {1286}
    pc.log_written(120)
    await pc.run()
    assert "helper_quiet" in pc.saved()["problems"]
    pc.gitea.broken = {"/actions/workflows/ci.yml/runs": GiteaError(500)}
    await pc.run(hours=1)
    assert "helper_quiet" in pc.saved()["problems"] and "Back to normal" not in " ".join(pc.pushes())


async def test_a_pr_that_clashes_with_main_is_not_ready(pc):  # noqa: F811
    pc.gitea.prs = [(1286, SHA)]
    pc.gitea.ci_runs = {SHA: [GREEN]}
    pc.gitea.approved = {1286}
    pc.gitea.clashing = {1286}
    pc.log_written(600)
    assert "helper_quiet" not in await pc.run() and pc.ntfy.sent == []


@pytest.mark.parametrize("label", ["draft", "changes-requested", "merge-conflict"])
async def test_a_pr_the_helper_refuses_is_not_ready(pc, label):  # noqa: F811
    pc.gitea.prs = [(1286, SHA)]
    pc.gitea.ci_runs = {SHA: [GREEN]}
    pc.gitea.approved = {1286}
    if label == "draft":
        pc.gitea.drafts = {1286}
    else:
        pc.gitea.extra_labels = [label]
    pc.log_written(600)
    assert "helper_quiet" not in await pc.run() and pc.ntfy.sent == []

"""The office self-check's reads (#1246): the Gitea parsers and read_self, with a fake Gitea."""

from datetime import datetime, timedelta, timezone

import pytest

from arvex.watch.gitea import GiteaError
from arvex.watch.office_read import (
    parse_has_ci,
    parse_newest_run,
    parse_release,
    parse_workflows,
    read_self,
)
from arvex.watch.office_read_self import NIGHTLY_WORKFLOW
from arvex.watch.self_checks import PrCi
from scripts import release_due
from scripts.release_due import due_at

from .office_selfcheck_helpers import NOW, SHA, FakeGitea, iso


def test_parse_workflows_keeps_only_file_names():
    answer = {"workflows": [{"id": "ci.yml", "state": "active"}, {"id": "a b; rm", "state": "disabled_manually"},
                            {"id": "x.yml"}]}
    assert parse_workflows(answer) == {"ci.yml": "active"}
    assert parse_workflows({"nope": 1}) is None


def test_parse_has_ci():
    assert parse_has_ci({"workflow_runs": [{"conclusion": "success"}]}) is True
    assert parse_has_ci({"workflow_runs": [{"conclusion": None}]}) is True  # still going
    assert parse_has_ci({"workflow_runs": [{"conclusion": "failure"}]}) is True  # it ran
    assert parse_has_ci({"workflow_runs": [{"conclusion": "cancelled"}]}) is False
    assert parse_has_ci({"workflow_runs": []}) is False
    assert parse_has_ci(None) is None


def test_parse_newest_run_skips_cancelled_but_not_skipped():
    old, new = iso(NOW - timedelta(hours=9)), iso(NOW)
    runs = [{"conclusion": "cancelled", "created_at": new}, {"conclusion": "success", "created_at": old}]
    assert parse_newest_run({"workflow_runs": runs}) == NOW - timedelta(hours=9)
    assert parse_newest_run({"workflow_runs": [{"conclusion": "skipped", "created_at": new}]}) == NOW
    assert parse_newest_run({"workflow_runs": []}) is None


def test_parse_release_skips_drafts_and_odd_tags():
    when = iso(NOW)
    assert parse_release([{"tag_name": "v1", "draft": True, "published_at": when},
                          {"tag_name": "../x y", "published_at": when},
                          {"tag_name": "v0", "published_at": when}]) == ("v0", NOW)
    assert parse_release([]) is None and parse_release(None) is None


async def test_read_self_only_gets_and_skips_the_release_reads_on_a_fresh_release():
    gitea = FakeGitea()
    found = await read_self(gitea, NOW, due_at)
    assert {c[0] for c in gitea.calls} == {"GET"}
    assert found.release_due is None and not any(c[1].startswith("/compare/") for c in gitea.calls)


async def test_read_self_uses_release_dues_rule_on_the_tag_and_the_nightly():
    gitea = FakeGitea()
    gitea.release_hours_ago = 40
    seen = []

    def due(now, tag, released, ahead, runs):
        seen.append((tag, released, ahead, runs))
        return due_at(now, tag, released, ahead, runs)
    found = await read_self(gitea, NOW, due)
    # v0.0.12 is before 0.0.15: the clean nightly 30 h ago made it due then (the bootstrap)
    assert found.release_due is True and found.release_due_at == NOW - timedelta(hours=30)
    [(tag, released, ahead, runs)] = seen
    assert (tag, released, ahead) == ("v0.0.12", NOW - timedelta(hours=40), 3) and runs[0]["conclusion"] == "success"
    [params] = [c[2] for c in gitea.calls if c[1] == f"/actions/workflows/{NIGHTLY_WORKFLOW}/runs" and c[2]
                and c[2].get("event")]
    assert params["event"] == release_due.NIGHTLY_EVENT and NIGHTLY_WORKFLOW == release_due.NIGHTLY_WORKFLOW


async def test_read_self_follows_the_weekly_rule_after_the_bootstrap():
    gitea = FakeGitea()  # NOW is Thursday 5 Nov, 2pm in Melbourne
    gitea.tag, gitea.release_hours_ago, gitea.nightly = "v0.0.15", 30, [("success", 80)]  # Monday 6am
    found = await read_self(gitea, NOW, due_at)
    assert found.release_due is False and found.release_due_at is None  # 0.0.15 came out this week
    gitea.release_hours_ago = 24 * 8  # last week's: due from this Monday 10am Melbourne (Sunday 23:00 UTC)
    found = await read_self(gitea, NOW, due_at)
    assert found.release_due is True and found.release_due_at == datetime(2026, 11, 1, 23, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("nightly, ahead", [([("failure", 5), ("success", 29)], 3), ([], 3), ([("success", 5)], 0)])
async def test_read_self_a_red_nightly_or_no_merges_are_no_release_due(nightly, ahead):
    gitea = FakeGitea()
    gitea.release_hours_ago, gitea.nightly, gitea.ahead = 30, nightly, ahead
    found = await read_self(gitea, NOW, due_at)
    assert found.release_due is False and found.release_due_at is None


@pytest.mark.parametrize("broken", ["/compare/v0.0.12...main", f"/actions/workflows/{NIGHTLY_WORKFLOW}/runs"])
async def test_read_self_release_due_is_unknown_when_a_read_fails(broken):
    gitea = FakeGitea()
    gitea.release_hours_ago = 30
    gitea.broken[broken] = GiteaError("HTTP 502")
    found = await read_self(gitea, NOW, due_at)
    assert found.release_at is not None and found.release_due is None


async def test_read_self_reads_every_page_of_prs():
    gitea = FakeGitea()
    gitea.prs = [(n, SHA) for n in range(1, 52)]
    gitea.ci_runs = {SHA: ["success"]}
    found = await read_self(gitea, NOW, lambda paths: False)
    assert len(found.prs) == 51


async def test_read_self_asks_for_the_commit_time_only_without_ci():
    gitea = FakeGitea()
    gitea.prs = [(1, SHA), (2, "b" * 40)]
    gitea.ci_runs = {SHA: ["success"]}
    found = await read_self(gitea, NOW, lambda paths: False)
    assert found.prs == (PrCi(1, True), PrCi(2, False, NOW - timedelta(hours=10)))
    assert [c[1] for c in gitea.calls if c[1].startswith("/git/")] == [f"/git/commits/{'b' * 40}"]


async def test_a_failed_part_is_unknown_and_the_rest_still_read():
    gitea = FakeGitea()
    gitea.broken = {"/actions/workflows": GiteaError(403), "/pulls": GiteaError(None),
                    "/actions/workflows/office-ci.yml/runs": GiteaError(500), "/releases": GiteaError(403)}
    found = await read_self(gitea, NOW, lambda paths: True)
    assert found.workflows is None and found.prs is None and found.release_at is None
    assert "office-ci.yml" not in found.last_run and "office-release.yml" in found.last_run


async def test_a_failed_ci_or_commit_read_leaves_that_pr_unknown():
    gitea = FakeGitea()
    gitea.prs = [(1, SHA)]
    gitea.broken = {"/actions/workflows/ci.yml/runs": GiteaError(500)}
    assert (await read_self(gitea, NOW, lambda paths: False)).prs == (PrCi(1, None),)
    gitea.broken = {f"/git/commits/{SHA}": GiteaError(500)}
    found = await read_self(gitea, NOW, lambda paths: False)
    assert found.prs == (PrCi(1, False, None),)  # no time for the commit: can't say it is six hours old

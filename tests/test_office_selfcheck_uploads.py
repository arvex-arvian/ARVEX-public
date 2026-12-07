"""The self-check's upload count (#1303): the cost cache and the artifact list it compares, and one whole run."""

import json
from datetime import timedelta

from arvex.watch.gitea import GiteaError
from arvex.watch.office_checks import UNKNOWN, Problem
from arvex.watch.office_read import read_self
from arvex.watch.office_read_self import ARTIFACT_PAGES
from arvex.watch.self_checks import Uploads
from arvex.watch.self_checks_uploads import check_uploads, parse_cost_cache, parse_saved_runs

from .office_selfcheck_helpers import NOW, FakeGitea, iso, world  # noqa: F401


class ArtifactGitea(FakeGitea):
    """FakeGitea that also lists artifacts, 50 a page, as Gitea does."""

    def __init__(self, clock=lambda: NOW):
        super().__init__(clock)
        self.artifacts = []  # names

    async def call(self, method, path, params=None, body=None):
        if path != "/actions/artifacts":
            return await super().call(method, path, params, body)
        self.calls.append((method, path, params))
        if path in self.broken:
            raise self.broken[path]
        page = params["page"]
        return {"artifacts": [{"name": n} for n in self.artifacts[(page - 1) * 50:page * 50]]}


def cache(tmp_path, *jobs, scanned=NOW):
    """A cost cache as office_dashboard.py writes it: job id -> when it ended, its run, cents (None: no cost)."""
    path = tmp_path / "cost-cache.json"
    path.write_text(json.dumps({"scanned": iso(scanned), "jobs": {
        str(i): {"at": iso(NOW - timedelta(hours=h)), "run": run, "cents": cents, "role": "qa-tester"}
        for i, (run, h, cents) in enumerate(jobs)}}))
    return path


def test_parse_cost_cache_keeps_runs_that_logged_a_cost():
    job = {"at": iso(NOW), "run": 7, "cents": 12, "role": "qa-tester"}
    text = json.dumps({"scanned": iso(NOW), "jobs": {
        "1": job, "2": {**job, "run": 8, "cents": None}, "3": {**job, "run": 9, "at": "soon"},
        "4": {**job, "run": "x;y"}, "5": {**job, "run": 10, "role": "a b"}, "6": {**job, "run": 11, "role": None}}})
    assert parse_cost_cache(text) == ((("7", "qa-tester", NOW),), NOW)
    assert parse_cost_cache(json.dumps({"jobs": {}})) == ((), None)
    assert parse_cost_cache("{not json") is None and parse_cost_cache("[]") is None


def test_parse_saved_runs_reads_the_run_id_from_cost_artifacts_only():
    answer = {"artifacts": [{"name": "office-cost-12c-7-1-qa-tester-abc123"}, {"name": "office-apicost-3c-8-1-x"},
                            {"name": "office-cost-3c-7-2-code-reviewer-0f0f0f"}, {"name": "coverage"},
                            {"name": None}]}
    assert parse_saved_runs(answer) == frozenset({("7", "qa-tester"), ("7", "code-reviewer")})
    assert parse_saved_runs(None) is None


async def test_no_cost_cache_asks_gitea_for_no_artifacts(tmp_path):
    gitea = ArtifactGitea()
    assert (await read_self(gitea, NOW, lambda paths: False, cost_cache=tmp_path / "missing.json")).uploads is None
    assert (await read_self(gitea, NOW, lambda paths: False)).uploads is None
    assert "/actions/artifacts" not in [c[1] for c in gitea.calls]


async def test_read_self_pairs_the_cache_with_every_page_of_artifacts(tmp_path):
    gitea = ArtifactGitea()
    gitea.artifacts = [f"other-{n}" for n in range(50)] + ["office-cost-5c-7-1-qa-tester-abc123"]
    found = await read_self(gitea, NOW, lambda paths: False, cost_cache=cache(tmp_path, (7, 1, 5), (8, 2, 9)))
    assert found.uploads == Uploads((("7", "qa-tester", NOW - timedelta(hours=1)),
                                     ("8", "qa-tester", NOW - timedelta(hours=2))),
                                    frozenset({("7", "qa-tester")}), NOW)
    assert [c[2]["page"] for c in gitea.calls if c[1] == "/actions/artifacts"] == [1, 2]


async def test_a_failed_or_endless_artifact_list_is_unknown(tmp_path):
    gitea = ArtifactGitea()
    gitea.broken = {"/actions/artifacts": GiteaError(500)}
    assert (await read_self(gitea, NOW, lambda paths: False, cost_cache=cache(tmp_path, (7, 1, 5)))).uploads is None
    gitea = ArtifactGitea()
    gitea.artifacts = [f"other-{n}" for n in range(50 * ARTIFACT_PAGES)]  # the last page read is still full
    assert (await read_self(gitea, NOW, lambda paths: False, cost_cache=cache(tmp_path, (7, 1, 5)))).uploads is None


async def test_a_failed_upload_is_pushed_once_and_clears_when_the_artifact_shows(world, tmp_path):  # noqa: F811
    world.gitea = ArtifactGitea(lambda: world.now)
    path = cache(tmp_path, (7, 1, 5), (8, 2, 9))
    world.gitea.artifacts = ["office-cost-5c-7-1-qa-tester-abc123"]
    line = await world.run(cost_cache=path)
    assert "upload_failed" in line
    assert world.pushes() == ["1 office run in the last 24 hours saved no cost artifact: the budget reads low."]
    world.gitea.artifacts.append("office-cost-9c-8-1-qa-tester-def456")
    await world.run(hours=1, cost_cache=path)
    assert world.pushes()[-1] == "Back to normal: no office run in the last day is missing its cost artifact."


async def test_an_unreadable_cost_cache_is_said_in_the_line(world, tmp_path):  # noqa: F811
    assert "uploads unknown" in await world.run(cost_cache=tmp_path / "missing.json")
    assert "uploads unknown" not in await world.run(hours=1)


def _jobs(*jobs, saved=(), scanned=NOW):
    """Uploads from (run, role, minutes ago) jobs and (run, role) artifacts."""
    return Uploads(tuple((run, role, NOW - timedelta(minutes=m)) for run, role, m in jobs), frozenset(saved), scanned)


def test_one_role_failing_in_a_run_whose_other_role_saved_is_counted():
    uploads = _jobs(("7", "qa-tester", 60), ("7", "code-reviewer", 60), saved={("7", "code-reviewer")})
    assert check_uploads(uploads, NOW) == Problem("upload_failed", False, 1)


def test_a_retried_attempt_that_saved_covers_its_run_and_role():
    # The cache keeps no attempt: two qa-tester jobs of run 7 and one artifact are one saved pair.
    assert check_uploads(_jobs(("7", "qa-tester", 90), ("7", "qa-tester", 30), saved={("7", "qa-tester")}), NOW) is None


def test_a_job_that_may_still_be_uploading_is_not_counted_yet():
    assert check_uploads(_jobs(("7", "qa-tester", 14)), NOW) is None
    assert check_uploads(_jobs(("7", "qa-tester", 15)), NOW) == Problem("upload_failed", False, 1)


def test_a_cache_the_dashboard_stopped_rewriting_is_unknown_not_fine():
    assert check_uploads(_jobs(scanned=NOW - timedelta(hours=3)), NOW) is None
    assert check_uploads(_jobs(scanned=NOW - timedelta(hours=3, minutes=1)), NOW) is UNKNOWN
    assert check_uploads(_jobs(scanned=None), NOW) is UNKNOWN
    assert check_uploads(_jobs(scanned=NOW + timedelta(minutes=5)), NOW) is UNKNOWN


async def test_a_stale_cache_is_said_in_the_line(world, tmp_path):  # noqa: F811
    world.gitea = ArtifactGitea(lambda: world.now)
    line = await world.run(cost_cache=cache(tmp_path, (7, 1, 5), scanned=NOW - timedelta(hours=4)))
    assert "uploads unknown" in line and "upload_failed" not in line

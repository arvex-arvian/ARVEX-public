"""The self-check of Dilshan's running copy of ARVEX (#1304): fake Gitea, fake git, fake clock. No network."""

from datetime import timedelta

from arvex.watch.gitea import GiteaError
from arvex.watch.office_checks import UNKNOWN, Problem
from arvex.watch.office_read import read_self
from arvex.watch.self_checks import SELF_IDS, run_self_checks, self_text

from .test_office_selfcheck import NOW, iso, snapshot, world  # noqa: F401

HEAD = "c" * 40


def copy_snapshot(behind, oldest_hours=None):
    oldest = None if oldest_hours is None else NOW - timedelta(hours=oldest_hours)
    return snapshot(copy_behind=behind, copy_oldest_at=oldest)


def test_a_copy_one_commit_behind_and_fresh_is_fine():
    assert run_self_checks(copy_snapshot(1, 2), NOW)["copy_behind"] is None
    assert run_self_checks(copy_snapshot(0), NOW)["copy_behind"] is None


def test_more_than_ten_commits_behind_is_a_problem_even_if_fresh():
    result = run_self_checks(copy_snapshot(11, 1), NOW)["copy_behind"]
    assert isinstance(result, Problem) and result.count == 11
    assert run_self_checks(copy_snapshot(10, 1), NOW)["copy_behind"] is None  # exactly ten is allowed


def test_a_missing_commit_older_than_a_day_is_a_problem_even_if_few():
    assert isinstance(run_self_checks(copy_snapshot(2, 25), NOW)["copy_behind"], Problem)
    assert run_self_checks(copy_snapshot(2, 23), NOW)["copy_behind"] is None


def test_an_unreadable_count_is_unknown_never_fine():
    assert run_self_checks(copy_snapshot(None), NOW)["copy_behind"] is UNKNOWN
    assert run_self_checks(snapshot(), NOW)["copy_behind"] is UNKNOWN  # nothing read at all


def test_a_small_count_with_an_unreadable_age_is_unknown_but_a_big_one_is_still_a_problem():
    assert run_self_checks(copy_snapshot(3), NOW)["copy_behind"] is UNKNOWN
    assert isinstance(run_self_checks(copy_snapshot(40), NOW)["copy_behind"], Problem)


def test_the_copy_check_has_its_id_and_its_words():
    assert "copy_behind" in SELF_IDS and "copy_behind:x" not in SELF_IDS
    problem = run_self_checks(copy_snapshot(47, 30), NOW)["copy_behind"]
    assert self_text([problem], []) == "ARVEX on Dilshan's PC is 47 commits behind main."
    assert "caught up" in self_text([], ["copy_behind"])


class CompareGitea:
    def __init__(self, answer, error=None):
        self.answer, self.error, self.calls = answer, error, []

    async def call(self, method, path, params=None, body=None):
        self.calls.append((method, path))
        if path.startswith("/compare/"):
            if self.error:
                raise self.error
            return self.answer
        if path == "/actions/workflows":
            return {"workflows": []}
        if path in ("/releases", "/pulls"):
            return []
        return {"workflow_runs": []}


def commit_at(hours_ago):
    return {"commit": {"committer": {"date": iso(NOW - timedelta(hours=hours_ago))}}}


async def test_read_self_counts_the_copys_lag_from_the_compare_with_main(monkeypatch, tmp_path):
    monkeypatch.setattr("arvex.update.head_sha", lambda copy: HEAD)
    gitea = CompareGitea({"total_commits": 47, "commits": [commit_at(30), commit_at(5)]})
    found = await read_self(gitea, NOW, lambda p: False, tmp_path)
    assert found.copy_behind == 47 and found.copy_oldest_at == NOW - timedelta(hours=30)
    assert ("GET", f"/compare/{HEAD}...main") in gitea.calls and {c[0] for c in gitea.calls} == {"GET"}


async def test_read_self_falls_back_to_the_commit_list_length(monkeypatch, tmp_path):
    monkeypatch.setattr("arvex.update.head_sha", lambda copy: HEAD)
    found = await read_self(CompareGitea({"commits": [commit_at(3), commit_at(2)]}), NOW, lambda p: False, tmp_path)
    assert found.copy_behind == 2


async def test_read_self_copy_is_unknown_when_gitea_or_git_cannot_answer(monkeypatch, tmp_path):
    monkeypatch.setattr("arvex.update.head_sha", lambda copy: HEAD)
    down = await read_self(CompareGitea(None, GiteaError(500)), NOW, lambda p: False, tmp_path)
    assert down.copy_behind is None and down.copy_oldest_at is None
    odd = await read_self(CompareGitea("surprise"), NOW, lambda p: False, tmp_path)
    assert odd.copy_behind is None
    monkeypatch.setattr("arvex.update.head_sha", lambda copy: None)  # the copy's git can't be read
    no_git = await read_self(CompareGitea({"total_commits": 1}), NOW, lambda p: False, tmp_path)
    assert no_git.copy_behind is None
    assert (await read_self(CompareGitea({}), NOW, lambda p: False)).copy_behind is None  # no copy folder given


async def test_the_hourly_self_check_prints_behind_n_and_tells_when_too_far_behind(world, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr("arvex.update.head_sha", lambda copy: HEAD)
    original = world.gitea.call

    async def call(method, path, params=None, body=None):
        if path.startswith(f"/compare/{HEAD}"):
            return {"total_commits": 12, "commits": [commit_at(30)]}
        return await original(method, path, params, body)

    world.gitea.call = call
    out = await world.run(copy=tmp_path)
    assert "behind:12" in out and "copy_behind" in out and len(world.ntfy.sent) == 1
    assert "12 commits behind" in world.pushes()[0]
    assert "copy_behind" in world.saved()["problems"]

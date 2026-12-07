"""#2290: a failed nightly full test run files one high-priority ticket and sends one push. #2338: each new finished
run is saved for the morning line first."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "office-pc"))

import nightly_guard  # noqa: E402


class Gitea:
    def __init__(self):
        self.posts = []

    def __call__(self, method, path, body=None):
        if path.startswith("/labels"):
            return [{"name": "bug", "id": 1}, {"name": "priority: high", "id": 3}]
        if path.startswith("/milestones"):
            return [{"title": "Office wiring", "id": 2}]
        self.posts.append(body)
        return {"number": 7}


def run(tmp_path, gitea, pushes, found):
    return nightly_guard.check(gitea, lambda line: None, lambda *a: pushes.append(a), newest=lambda: found,
                               read=lambda job: "x FAILED tests/test_a.py::t - boom\n", state_file=tmp_path / "s.json")


def test_a_red_nightly_files_one_ticket_and_one_push(tmp_path):
    gitea, pushes = Gitea(), []
    assert run(tmp_path, gitea, pushes, (1, 2, [5], 100, 6)) == 7
    assert run(tmp_path, gitea, pushes, (1, 2, [5], 100, 6)) is None  # the same run is handled once
    assert len(gitea.posts) == 1 and "tests/test_a.py::t" in gitea.posts[0]["body"]
    assert gitea.posts[0]["labels"] == [1, 3] and gitea.posts[0]["milestone"] == 2
    assert len(pushes) == 1


def test_a_red_noon_run_after_a_red_midnight_run_files_its_own_ticket_the_same_way(tmp_path):
    # #2372: the full suite runs at 12:30am and 12:30pm Melbourne. Each red run is new, so each gets one ticket and
    # one push, with the same title, labels and milestone, and nothing in them says "last night".
    gitea, pushes = Gitea(), []
    assert run(tmp_path, gitea, pushes, (10, 2, [5], 100, 12)) == 7
    assert run(tmp_path, gitea, pushes, (11, 2, [6], 200, 12)) == 7
    assert run(tmp_path, gitea, pushes, (11, 2, [6], 200, 12)) is None
    first, second = gitea.posts
    assert first["title"] == second["title"] == "Nightly tests failed: 1 failing on main"
    assert first["labels"] == second["labels"] and first["milestone"] == second["milestone"]
    assert "(run 11)" in second["body"] and len(pushes) == 2
    assert not any("last night" in text for _, text in pushes)


def test_a_green_nightly_or_none_yet_stays_quiet(tmp_path):
    gitea, pushes = Gitea(), []
    assert run(tmp_path, gitea, pushes, (2, 1, [], 100, 6)) is None
    assert run(tmp_path, gitea, pushes, None) is None
    assert not gitea.posts and not pushes


def test_a_log_that_cannot_be_read_still_files_the_ticket(tmp_path):
    gitea, pushes = Gitea(), []

    def gone(job):
        raise OSError("404")

    nightly_guard.check(gitea, lambda line: None, lambda *a: pushes.append(a), newest=lambda: (3, 2, [5], 100, 6),
                        read=gone, state_file=tmp_path / "s.json")
    assert len(gitea.posts) == 1 and "read the run" in gitea.posts[0]["body"]


def result(tmp_path):
    return json.loads((tmp_path / "nightly_result.json").read_text(encoding="utf-8"))


def test_a_green_run_is_saved_for_the_morning_line(tmp_path):
    run(tmp_path, Gitea(), [], (4, 1, [], 1764602760, 6))
    assert result(tmp_path) == {"run": 4, "at": 1764602760, "passed": True, "jobs": 6, "ticket": None}


@pytest.mark.parametrize("status", [2, 3])  # failed, and cancelled: both count as failed
def test_a_red_run_is_saved_with_its_ticket(tmp_path, status):
    run(tmp_path, Gitea(), [], (5, status, [5], 1764602760, 6))
    assert result(tmp_path) == {"run": 5, "at": 1764602760, "passed": False, "jobs": 6, "ticket": 7}


def test_the_result_is_saved_before_the_ticket_call_that_raises(tmp_path):
    def down(method, path, body=None):
        raise OSError("gitea down")

    with pytest.raises(OSError):
        run(tmp_path, down, [], (6, 2, [5], 1764602760, 6))
    assert result(tmp_path) == {"run": 6, "at": 1764602760, "passed": False, "jobs": 6, "ticket": None}
    assert not (tmp_path / "s.json").exists()  # the next round still files the ticket


def test_an_older_run_does_not_replace_a_newer_result(tmp_path):
    gitea = Gitea()
    run(tmp_path, gitea, [], (9, 1, [], 1764602760, 6))
    assert run(tmp_path, gitea, [], (8, 2, [5], 1764500000, 6)) is None  # run 9 vanished from Gitea
    assert result(tmp_path)["run"] == 9 and not gitea.posts


def test_a_result_file_that_cannot_be_written_still_files_the_ticket(tmp_path):
    (tmp_path / "nightly_result.json").mkdir()  # writing over a folder raises OSError
    gitea = Gitea()
    assert run(tmp_path, gitea, [], (7, 2, [5], 1764602760, 6)) == 7 and len(gitea.posts) == 1

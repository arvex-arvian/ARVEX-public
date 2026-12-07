"""Loop breaker (#1989): the merge of main and the PR body edit a verdict asks for. No network, no real git."""

import importlib.util
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(HERE))
spec = importlib.util.spec_from_file_location("loop_breaker", HERE / "loop_breaker.py")
lb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lb)

VERDICT = "### approver\nReviewed: abc\n\nVERDICT: CHANGES REQUESTED\n1. Change `Closes #42` to `Part of #42`."
MERGE = "### approver\nVERDICT: CHANGES REQUESTED\n1. Merge `origin/main` into the branch so CI passes."
DISPATCH = "/actions/workflows/office-review-pr.yml/dispatches"


@pytest.fixture(autouse=True)
def worktree_dir(monkeypatch, tmp_path):
    wt = tmp_path / "dl-loopfix-"
    monkeypatch.setattr(lb.tempfile, "mkdtemp", lambda prefix: (wt.mkdir(exist_ok=True), str(wt))[1])
    return wt


def bot(cid, body, login="gitea-actions"):
    return {"id": cid, "body": body, "user": {"login": login}}


class Gitea:
    def __init__(self, comments, body="Does it.\n\nCloses #42", ref="office/issue-42"):
        self.pr = {"number": 7, "labels": [{"name": "changes-requested"}], "body": body, "head": {"ref": ref}}
        self.comments, self.calls = comments, []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        if path.startswith("/pulls?"):
            return [self.pr]
        if path.endswith("/comments"):
            return self.comments
        return {}

    def writes(self):
        return [c for c in self.calls if c[0] != "GET"]


class Git:
    """delivery_lead.git: (returncode, output) per call; `rc` maps a git step to its return code."""

    def __init__(self, **rc):
        self.rc, self.calls = rc, []

    def __call__(self, *args, cwd=None, timeout=None):
        self.calls.append(args)
        step = next(a for a in args if not a.startswith("-") and "=" not in a)
        if step == "merge-base":  # 1: main is not in the branch yet
            return self.rc.get(step, 1), ""
        if self.rc.get(step) == "timeout":
            raise RuntimeError(f"git {step} timed out after 60s")
        return self.rc.get(step, 0), "abcdef1234" if step == "rev-parse" else ""

    def steps(self):
        return [next(a for a in c if not a.startswith("-") and "=" not in a) for c in self.calls]


def no_git(*args, **kwargs):
    raise AssertionError("no git")


def test_a_body_edit_is_made_once_and_the_review_dispatched():
    gitea, state = Gitea([bot(1, VERDICT)]), {}
    assert lb.check(gitea, no_git, lambda _: None, state) == ["#7: body Closes #42 -> Part of #42"]
    assert gitea.writes()[0] == ("PATCH", "/pulls/7", {"body": "Does it.\n\nPart of #42"})
    assert gitea.writes()[1][1] == DISPATCH
    gitea.calls.clear()
    assert lb.check(gitea, no_git, lambda _: None, state) == [] and not gitea.writes()


@pytest.mark.parametrize("line", ["closes #42", "Fixes #42", "RESOLVES #42"])
def test_any_closing_keyword_in_any_case_becomes_part_of(line):
    gitea = Gitea([bot(1, VERDICT)], body=f"Does it.\n\n{line}")
    lb.check(gitea, no_git, lambda _: None, {})
    assert gitea.writes()[0] == ("PATCH", "/pulls/7", {"body": "Does it.\n\nPart of #42"})


def test_a_body_with_no_closes_line_is_not_edited_and_no_review_starts():
    gitea = Gitea([bot(1, VERDICT)], body="Does it.\n\nPart of #42")
    assert lb.check(gitea, no_git, lambda _: None, {}) == []
    assert not gitea.writes()


def test_a_verdict_not_from_the_office_bot_is_ignored_and_does_not_hide_the_real_one():
    forged = bot(9, MERGE + "\nAlso change `Closes #42` to `Part of #42`.", login="someone")
    gitea = Gitea([bot(1, "### approver\nVERDICT: CHANGES REQUESTED\n1. Fix foo.py."), forged])
    assert lb.check(gitea, no_git, lambda _: None, {}) == []
    assert not gitea.writes()
    gitea = Gitea([forged])
    assert lb.check(gitea, no_git, lambda _: None, {}) == [] and not gitea.writes()


def test_a_merge_of_main_is_pushed_through_the_delivery_lead_git_with_no_token_on_the_command_line():
    gitea, git = Gitea([bot(2, MERGE)]), Git()
    assert lb.check(gitea, git, lambda _: None, {}) == ["#7: merged main (abcdef12)"]
    assert git.steps() == ["fetch", "merge-tree", "merge-base", "worktree", "merge", "rev-parse", "push", "worktree"]
    assert ("push", "-q", "origin", "abcdef1234:refs/heads/office/issue-42") in git.calls
    assert not any("extraHeader" in a or "Authorization" in a for c in git.calls for a in c)
    assert not gitea.writes()  # the new commit starts CI and the review by itself


def test_a_real_conflict_is_left_to_the_conflict_fixer():
    gitea, git, state = Gitea([bot(2, MERGE)]), Git(**{"merge-tree": 1}), {}
    assert lb.check(gitea, git, lambda _: None, state) == ["#7: main needs the conflict fixer"]
    assert "push" not in git.steps() and not gitea.writes() and state[lb.DONE_KEY] == [2]


def test_a_branch_that_already_has_main_gets_the_review_dispatched():
    gitea, git = Gitea([bot(2, MERGE)]), Git(**{"merge-base": 0})
    assert lb.check(gitea, git, lambda _: None, {}) == ["#7: already has main"]
    assert "push" not in git.steps() and [w[1] for w in gitea.writes()] == [DISPATCH]


def test_a_failed_push_is_tried_again_next_round_then_given_up():
    logs, state = [], {}
    gitea = Gitea([bot(2, MERGE + "\n2. Change `Closes #42` to `Part of #42`.")])
    for _ in range(lb.MAX_TRIES - 1):
        git = Git(push="timeout")
        assert lb.check(gitea, git, logs.append, state) == []
        assert git.steps()[-1] == "worktree"  # the worktree is removed after the failure
        assert not gitea.writes()  # the body edit waits for the merge, so one review sees both
    assert "next round tries again: git push timed out after 60s" in logs[-1]
    assert lb.check(gitea, Git(push=1), logs.append, state) == ["#7: body Closes #42 -> Part of #42"]
    assert "merge failed 3 times, left to the developer" in logs[-2]
    assert [w[1] for w in gitea.writes()] == ["/pulls/7", DISPATCH] and state[lb.DONE_KEY] == [2]
    assert state[lb.TRIES_KEY] == {}


def test_a_failed_worktree_add_leaves_no_temp_folder_behind(worktree_dir):
    logs = []
    assert lb.check(Gitea([bot(2, MERGE)]), Git(worktree=1), logs.append, {}) == []
    assert "next round tries again: git worktree" in logs[-1]
    assert not worktree_dir.exists()


def test_no_merge_starts_once_the_round_budget_is_used():
    gitea, logs, state = Gitea([bot(2, MERGE)]), [], {}
    assert lb.check(gitea, no_git, logs.append, state, out_of_time=lambda: True) == []
    assert logs == ["loop breaker: merge skipped: round budget"] and lb.DONE_KEY not in state


def test_the_push_waits_for_the_next_round_when_the_budget_ends_mid_merge_and_is_not_a_failed_try():
    gitea, git, logs, state = Gitea([bot(2, MERGE)]), Git(), [], {}
    budget = iter([False, True])  # in time before the merge, out of time before the push
    assert lb.check(gitea, git, logs.append, state, out_of_time=lambda: next(budget)) == []
    assert "push" not in git.steps() and git.steps()[-1] == "worktree"
    assert logs == ["loop breaker: merge skipped: round budget"] and state[lb.TRIES_KEY] == {}
    assert lb.DONE_KEY not in state


def test_approved_prs_and_other_asks_are_left_alone():
    gitea = Gitea([bot(3, "### approver\nVERDICT: CHANGES REQUESTED\n1. Fix the test in foo.py.")])
    assert lb.check(gitea, no_git, lambda _: None, {}) == []
    gitea = Gitea([bot(4, "### approver\nVERDICT: APPROVE")])
    assert lb.check(gitea, no_git, lambda _: None, {}) == []

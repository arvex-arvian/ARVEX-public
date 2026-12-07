"""Merge helper (#2337): a green PR behind main is caught up and re-checked before it merges, never merged stale."""

import importlib.util
import json
import pathlib
import sys
import types

import pytest

sys.modules.setdefault("import_bundles", types.SimpleNamespace(AUTH="", call=None))  # no token file, no Gitea
_argv, sys.argv = sys.argv, ["auto_merge2.py"]  # the helper reads its plan files from argv at import
spec = importlib.util.spec_from_file_location(
    "auto_merge2", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "auto_merge2.py")
am = importlib.util.module_from_spec(spec)
spec.loader.exec_module(am)
sys.argv = _argv

OLD, NEW, NEWER = "a" * 40, "b" * 40, "c" * 40  # PR heads: approved, after one catch-up, after a second
MAIN, MAIN2 = "1" * 40, "2" * 40  # main's tip, and main's tip after it moved again


class Git:
    """The wt-auto worktree: which heads already contain which main tips, and what a catch-up pushes."""

    def __init__(self, contains=(), is_ancestor_rc=None):
        self.main, self.contains, self.is_ancestor_rc = MAIN, set(contains), is_ancestor_rc
        self.calls, self.pushed, self.next_heads = [], [], [NEW, NEWER]

    def run(self, *a, **kw):
        self.calls.append(a)
        rc, out = 0, ""
        if a[0] == "merge-base" and a[1] == "--is-ancestor":
            rc = self.is_ancestor_rc if self.is_ancestor_rc is not None else int((a[2], a[3]) not in self.contains)
        elif a[0] == "rev-parse":
            out = self.main + "\n"
        return types.SimpleNamespace(returncode=rc, stdout=out, stderr="fatal: bad object" if rc > 1 else "")

    def popen(self, argv, **kw):
        """subprocess.Popen for the freshness check: git with wt-auto's options, answered by run()."""
        assert argv[0] == "git" and kw.get("stdout") is FakeSubprocess.PIPE, "the check reads git's output by pipe"
        r = self.run(*argv[argv.index(am.W) + 1:])
        return Proc(r.returncode, r.stdout, r.stderr)

    def git(self, *a, check=True):
        self.calls.append(a)
        if a[:2] == ("rev-parse", "refs/remotes/gitea/main"):
            return self.main
        if a[:2] == ("rev-parse", "HEAD"):
            new = self.next_heads.pop(0)
            self.contains.add((self.main, new))  # a clean merge of main: the new head has this main tip
            return new
        if a[0] == "push":
            self.pushed.append(a[-1])
        return ""

    def catch_ups(self):
        return [c for c in self.calls if c[0] == "checkout"]  # catch_up() checks the PR head out; the check doesn't


class Proc:
    """A git process. `hang`: its pipe stays open until the whole tree is killed (git-remote-http.exe, #1653)."""

    def __init__(self, rc=0, out="", err="", hang=False):
        self.returncode, self.out, self.err, self.hang, self.pid = rc, out, err, hang, 4242
        self.waits, self.tree_killed = [], False

    def communicate(self, timeout=None):
        self.waits.append(timeout)
        assert timeout is not None, "communicate() with no timeout waits forever on a pipe a child still holds"
        if self.hang and not self.tree_killed:
            raise am.subprocess.TimeoutExpired("git", timeout)
        return self.out, self.err

    def kill(self):
        pass  # git.exe only: on Windows its child keeps the pipe open


class FakeSubprocess:
    PIPE, TimeoutExpired = -1, am.subprocess.TimeoutExpired

    def __init__(self, git):
        self.Popen, self.taskkills, self.procs = git.popen, [], []

    def run(self, argv, **kw):
        assert argv[:4] == ["taskkill", "/F", "/T", "/PID"] and kw.get("timeout")
        self.taskkills.append(argv[-1])
        for proc in self.procs:
            proc.tree_killed = True


class Gitea:
    def __init__(self, head):
        self.head, self.posted = head, []

    def __call__(self, method, path, body=None):
        if method == "POST":
            self.posted.append((path, body))
            return {}
        if path == "/labels?limit=100":
            return [{"name": "ready-to-merge", "id": 7}]
        if path.startswith("/pulls/"):
            return {"merged": False, "state": "open", "mergeable": True,
                    "head": {"sha": self.head, "ref": "office/issue-5"}}
        raise AssertionError(path)

    def merges(self):
        return [b["head_commit_id"] for p, b in self.posted if p.endswith("/merge")]


class Office:
    """Runs merge_loop.main() for a given number of rounds on a fake clock, with git, Gitea and CI faked."""

    def __init__(self, monkeypatch, tmp_path, git, head=OLD, ci=None, between=None):
        self.git, self.gitea, self.ci, self.logs, self.states = git, Gitea(head), dict(ci or {}), [], []
        self.between = between or (lambda office, done: None)
        plan = tmp_path / "plan.json"
        plan.write_text(json.dumps({"5": ["Fix it (#5)", OLD[:7], [], f"approved {OLD[:7]}"]}), encoding="utf-8")
        self.subprocess = FakeSubprocess(git)
        for name, value in {"__file__": str(tmp_path / "auto_merge2.py"), "PLANS": [plan], "OUT": tmp_path,
                            "subprocess": self.subprocess,
                            "ensure_worktree": lambda: None, "call": self.gitea, "run": git.run, "git": git.git,
                            "ci": lambda sha: self.ci.get(sha), "log": self.logs.append,
                            "write_state": lambda p, n: self.states.append((dict(p), list(n)))}.items():
            monkeypatch.setattr(am, name, value, raising=False)

    def rounds(self, monkeypatch, count):
        clock = {"t": 0.0, "done": 0}

        def sleep(seconds):
            clock["done"] += 1
            self.between(self, clock["done"])
            clock["t"] = 1e12 if clock["done"] >= count else clock["t"] + seconds

        monkeypatch.setattr(am.merge_loop, "time", types.SimpleNamespace(time=lambda: clock["t"], sleep=sleep))
        am.main()
        return self.states[clock["done"] - 1]  # the plan and notes at the end of the last round


def test_a_green_head_behind_main_is_caught_up_and_not_merged_in_the_same_round(monkeypatch, tmp_path):
    office = Office(monkeypatch, tmp_path, Git(), ci={OLD: True})
    plan, _ = office.rounds(monkeypatch, 1)
    assert office.gitea.merges() == [] and office.git.pushed == [f"{NEW}:refs/heads/office/issue-5"]
    assert plan["5"][1] == NEW[:7] and "approval carried over from aaaaaaa" in plan["5"][3]
    assert f"#5 behind main {MAIN[:7]}: caught up to {NEW[:7]}, waiting for checks" in office.logs


def test_an_up_to_date_green_head_merges_with_no_catch_up(monkeypatch, tmp_path):
    office = Office(monkeypatch, tmp_path, Git(contains={(MAIN, OLD)}), ci={OLD: True})
    office.rounds(monkeypatch, 1)
    assert office.gitea.merges() == [OLD] and office.git.pushed == [] and office.git.catch_ups() == []


def test_a_caught_up_head_still_pending_is_not_merged_then_merges_once_green(monkeypatch, tmp_path):
    def between(office, done):
        office.gitea.head = NEW  # the pushed head shows on the PR
        if done == 2:
            office.ci[NEW] = True  # the one extra smoke run on the new head finished green

    office = Office(monkeypatch, tmp_path, Git(), ci={OLD: True}, between=between)
    office.rounds(monkeypatch, 3)
    assert office.gitea.merges() == [NEW] and len(office.git.pushed) == 1


def test_main_moving_during_the_run_catches_up_once_more_and_once_per_main_tip(monkeypatch, tmp_path):
    def between(office, done):
        office.gitea.head = NEW if done < 2 else NEWER
        office.ci.update({NEW: True, NEWER: done >= 4 or None})
        if done == 1:
            office.git.main = MAIN2  # another PR merged while #5's new run was going

    office = Office(monkeypatch, tmp_path, Git(), ci={OLD: True}, between=between)
    office.rounds(monkeypatch, 5)
    assert office.git.pushed == [f"{NEW}:refs/heads/office/issue-5", f"{NEWER}:refs/heads/office/issue-5"]
    assert office.gitea.merges() == [NEWER]


def test_the_same_main_tip_is_never_caught_up_twice(monkeypatch, tmp_path):
    git = Git()
    office = Office(monkeypatch, tmp_path, git, ci={OLD: True, NEW: True})
    git.next_heads = [NEW]
    office.gitea.head = OLD  # Gitea still shows the old head, so the next round sees it behind the same main again
    hold = am.merge_loop.merge_fresh.hold
    plan, notes, tried = {"5": ["t", OLD[:7], [], "n"]}, [], {}
    pr = {"head": {"sha": OLD, "ref": "office/issue-5"}}
    assert hold(am.LIVE, "5", pr, None, plan, notes, tried) is True
    assert hold(am.LIVE, "5", pr, None, plan, notes, tried) is True
    assert len(git.pushed) == 1 and office.gitea.merges() == []


def test_a_clash_on_catch_up_goes_to_the_builder_and_is_not_merged(monkeypatch, tmp_path):
    office = Office(monkeypatch, tmp_path, Git(), ci={OLD: True})
    monkeypatch.setattr(am, "catch_up", lambda n, pr, base: None)
    plan, notes = office.rounds(monkeypatch, 1)
    assert office.gitea.merges() == [] and "5" not in plan and "#5 clashes with main and needs the builder" in notes


def test_changed_patches_on_catch_up_wait_for_a_diff_only_re_review(monkeypatch, tmp_path):
    office = Office(monkeypatch, tmp_path, Git(), ci={OLD: True})
    monkeypatch.setattr(am, "catch_up", lambda n, pr, base: (NEW, False))
    plan, notes = office.rounds(monkeypatch, 1)
    assert office.gitea.merges() == [] and "5" not in plan and any("diff-only re-review" in x for x in notes)


def test_a_failed_freshness_check_never_merges_and_tries_again_next_round(monkeypatch, tmp_path):
    office = Office(monkeypatch, tmp_path, Git(is_ancestor_rc=128), ci={OLD: True})
    plan, _ = office.rounds(monkeypatch, 2)
    assert office.gitea.merges() == [] and "5" in plan
    assert len([x for x in office.logs if "#5 error" in x and "bad object" in x]) == 2


@pytest.mark.parametrize("windows", [True, False])
def test_a_stalled_fetch_ends_the_round_and_kills_the_whole_git_tree(monkeypatch, tmp_path, windows):
    office = Office(monkeypatch, tmp_path, Git(), ci={OLD: True})
    procs = office.subprocess.procs

    def popen(argv, **kw):
        procs.append(Proc(hang=True))  # Gitea took the connection, then stalled; git.exe's child holds the pipe
        return procs[-1]

    office.subprocess.Popen = popen
    monkeypatch.setattr(am.merge_loop.merge_fresh, "WINDOWS", windows)
    if not windows:  # elsewhere killing git.exe closes its pipe
        monkeypatch.setattr(Proc, "kill", lambda self: setattr(self, "tree_killed", True))
    plan, _ = office.rounds(monkeypatch, 2)
    assert office.gitea.merges() == [] and "5" in plan and len(procs) == 2  # each round ended, then tried again
    assert all(p.waits == [am.merge_loop.merge_fresh.GIT_TIMEOUT, 5] for p in procs)
    assert office.subprocess.taskkills == (["4242", "4242"] if windows else [])
    errors = [x for x in office.logs if "#5 error" in x]
    assert len(errors) == 2 and all("git fetch timed out after 120s" in x for x in errors)


def test_a_catch_up_that_raised_is_tried_again_next_round(monkeypatch, tmp_path):
    office = Office(monkeypatch, tmp_path, Git(), ci={OLD: True})
    calls = []

    def catch_up(n, pr, base):
        calls.append(n)
        if len(calls) == 1:
            raise RuntimeError("git push: remote hung up")
        return NEW, True

    monkeypatch.setattr(am, "catch_up", catch_up)
    plan, _ = office.rounds(monkeypatch, 2)
    assert calls == ["5", "5"] and plan["5"][1] == NEW[:7] and office.gitea.merges() == []
    assert f"#5 behind main {MAIN[:7]}: caught up to {NEW[:7]}, waiting for checks" in office.logs


def test_a_head_with_checks_still_running_is_not_fetched_for_freshness(monkeypatch, tmp_path):
    office = Office(monkeypatch, tmp_path, Git(), ci={})
    office.rounds(monkeypatch, 1)
    assert office.git.calls == [] and office.gitea.merges() == []

"""The niche-scan scratch checkout (#1342): fixed steps, refused paths, failures that keep the inbox. Starts no git."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from scripts import scratch_checkout as sc

NOTE = "2026-12-04-0743.md"


class FakeRunner:
    """Stands in for subprocess.run: records each call and answers by the first matching key in `codes`."""

    def __init__(self, codes: dict[str, int] | None = None, raise_on: str = "", exc: Exception | None = None):
        self.calls: list[tuple[list[str], Path, dict]] = []
        self.codes = codes or {}
        self.raise_on, self.exc = raise_on, exc

    def __call__(self, args, cwd, **kwargs):
        self.calls.append((list(args), Path(cwd), kwargs))
        line = " ".join(args)
        if self.raise_on and self.raise_on in line:
            raise self.exc
        if "worktree add" in line:  # what git does: a worktree with a .git file
            tree = Path(args[-2])
            tree.mkdir(parents=True)
            (tree / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
        code = next((c for key, c in self.codes.items() if key in line), 1 if "diff --cached" in line else 0)
        return subprocess.CompletedProcess(args, code, stdout="out\n", stderr="err\n")

    def lines(self) -> list[str]:
        return [" ".join(args) for args, _, _ in self.calls]


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    inbox = tmp_path / ".scratch" / "niche-scan-inbox"
    inbox.mkdir(parents=True)
    (inbox / NOTE).write_text("# scan\n", encoding="utf-8")
    return tmp_path


def link(path: Path, target: Path) -> None:
    try:
        path.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("symlinks need a privilege on this Windows account")


def test_the_steps_run_in_order_and_the_note_lands_in_the_worktree(repo, capsys):
    runner = FakeRunner()
    assert sc.run(repo, runner) == 0
    tree = repo / ".scratch" / "niche-scan"
    assert runner.lines()[:2] == ["git worktree prune", f"git worktree add -B scratch/niche-scan {tree} origin/main"]
    notes = "dilshans-requests/earning/niche-scans"
    assert runner.lines()[2:5] == [
        f"git add -- {notes}/{NOTE}",
        "git diff --cached --quiet",
        f"git commit -m Niche scan notes: 2026-12-04-0743 -- {notes}/{NOTE}",
    ]
    assert runner.calls[-1][0][1:] == ["-m", "pytest", "-q"] and runner.calls[-1][1] == tree
    assert (tree / notes / NOTE).read_text(encoding="utf-8") == "# scan\n"
    assert (repo / ".scratch" / "niche-scan-inbox" / "done" / NOTE).is_file()
    assert not (repo / ".scratch" / "niche-scan-inbox" / NOTE).exists()
    assert "moved 1 note(s)" in capsys.readouterr().out


def test_no_call_pushes_fetches_uses_a_shell_or_runs_without_a_timeout(repo):
    runner = FakeRunner()
    sc.run(repo, runner)
    for args, _, kwargs in runner.calls:
        assert not {"push", "fetch", "pull", "clean", "rm"} & set(args)
        assert "shell" not in kwargs and kwargs["timeout"] > 0


def test_an_existing_worktree_is_reset_in_place(repo):
    tree = repo / ".scratch" / "niche-scan"
    tree.mkdir()
    (tree / ".git").write_text("gitdir: elsewhere\n", encoding="utf-8")
    runner = FakeRunner()
    assert sc.run(repo, runner) == 0
    assert runner.lines()[0] == "git checkout --force -B scratch/niche-scan origin/main"
    assert runner.calls[0][1] == tree


def test_a_folder_that_is_not_a_worktree_is_refused_before_any_git_call(repo, capsys):
    (repo / ".scratch" / "niche-scan").mkdir()  # git -C here would reset the main checkout
    runner = FakeRunner()
    assert sc.run(repo, runner) == 2
    assert runner.calls == [] and "not a git worktree" in capsys.readouterr().out


def test_a_missing_inbox_is_refused(tmp_path, capsys):
    (tmp_path / ".scratch").mkdir()
    assert sc.run(tmp_path, FakeRunner()) == 2
    assert "niche-scan-inbox is missing" in capsys.readouterr().out


def test_a_missing_scratch_area_is_refused(tmp_path, capsys):
    assert sc.run(tmp_path, FakeRunner()) == 2
    assert "scratch area" in capsys.readouterr().out


def test_an_inbox_linked_outside_the_scratch_area_is_refused(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / NOTE).write_text("x", encoding="utf-8")
    (tmp_path / "repo" / ".scratch").mkdir(parents=True)
    link(tmp_path / "repo" / ".scratch" / "niche-scan-inbox", outside)
    runner = FakeRunner()
    assert sc.run(tmp_path / "repo", runner) == 2 and runner.calls == []


def test_a_scratch_area_linked_outside_the_repo_is_refused(tmp_path):
    outside = tmp_path / "outside"
    (outside / "niche-scan-inbox").mkdir(parents=True)
    (tmp_path / "repo").mkdir()
    link(tmp_path / "repo" / ".scratch", outside)
    assert sc.run(tmp_path / "repo", FakeRunner()) == 2


def test_a_done_folder_linked_outside_is_refused_before_any_git_call(repo, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    link(repo / ".scratch" / "niche-scan-inbox" / "done", outside)
    runner = FakeRunner()
    assert sc.run(repo, runner) == 2 and runner.calls == []


def test_only_regular_dated_notes_are_collected(repo, tmp_path):
    inbox = repo / ".scratch" / "niche-scan-inbox"
    (inbox / "notes.md").write_text("x", encoding="utf-8")
    (inbox / "2026-12-04-0743.md.bak").write_text("x", encoding="utf-8")
    (inbox / "2026-12-05-0743.md").mkdir()
    assert sc.collect_notes(inbox) == [inbox / NOTE]
    outside = tmp_path / "secret.md"
    outside.write_text("x", encoding="utf-8")
    link(inbox / "2026-12-06-0743.md", outside)
    assert sc.collect_notes(inbox) == [inbox / NOTE]


def test_an_empty_inbox_does_nothing(tmp_path, capsys):
    (tmp_path / ".scratch" / "niche-scan-inbox").mkdir(parents=True)
    runner = FakeRunner()
    assert sc.run(tmp_path, runner) == 0 and runner.calls == []
    assert "nothing to do" in capsys.readouterr().out


@pytest.mark.parametrize(
    "runner, named",
    [
        (FakeRunner({"-m pytest": 1}), "pytest: exit 1"),  # "-m": the temp folder's own name has "pytest" in it
        (FakeRunner({"worktree add": 128}), "create worktree: exit 128"),
        (FakeRunner({"git commit": 1}), "commit: exit 1"),
        (FakeRunner(raise_on="-m pytest", exc=subprocess.TimeoutExpired("x", 600)), "pytest: timed out after 600 s"),
        (FakeRunner(raise_on="worktree prune", exc=FileNotFoundError("git")), "could not start git"),
    ],
)
def test_a_failed_or_hung_step_exits_1_names_the_step_and_keeps_the_inbox(repo, capsys, runner, named):
    assert sc.run(repo, runner) == 1
    out = capsys.readouterr().out
    assert named in out and "the inbox is left as it was" in out
    assert (repo / ".scratch" / "niche-scan-inbox" / NOTE).is_file()
    assert not (repo / ".scratch" / "niche-scan-inbox" / "done").exists()


def test_notes_already_on_main_skip_the_commit_but_still_run_pytest(repo, capsys):
    runner = FakeRunner({"diff --cached": 0})
    assert sc.run(repo, runner) == 0
    assert not any(line.startswith("git commit") for line in runner.lines())
    assert "-m pytest" in runner.lines()[-1] and "nothing new to commit" in capsys.readouterr().out


def test_any_argument_is_refused(capsys):
    assert sc.main(["--path", "C:/"]) == 2
    assert "takes no arguments" in capsys.readouterr().out

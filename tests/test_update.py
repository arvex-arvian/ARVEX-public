"""The safe self-update (#1304): real git in temporary folders, a fake pip, a fake clock. No network."""

import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from arvex import update
from arvex.update import IdleGate, Refusal, UpdateStatus

GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com"}


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, check=True,
                          env={**os.environ, **GIT_ENV})
    return done.stdout.strip()


def commit(repo: Path, files: dict[str, str], message: str = "c") -> None:
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", message)


class World:
    """An `origin` with a main branch, a `copy` cloned from it (Dilshan's PC), and a pusher to add commits."""

    def __init__(self, tmp_path: Path) -> None:
        self.origin = tmp_path / "origin.git"
        self.work = tmp_path / "work"
        self.copy = tmp_path / "copy"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(self.origin)], check=True)
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.work)], check=True,
                       capture_output=True)
        git(self.work, "checkout", "-q", "-b", "main")
        commit(self.work, {"README.md": "one", "requirements.lock": "lock-1\n", ".gitignore": "*.local\n"})
        git(self.work, "push", "-q", "origin", "main")
        subprocess.run(["git", "clone", "-q", str(self.origin), str(self.copy)], check=True, capture_output=True)

    def push(self, files: dict[str, str], message: str = "c") -> None:
        commit(self.work, files, message)
        git(self.work, "push", "-q", "origin", "main")

    def fetch(self) -> None:
        git(self.copy, "fetch", "-q", "origin", "main")

    def head(self) -> str:
        return git(self.copy, "rev-parse", "HEAD")


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def tree(root: Path) -> dict[str, bytes]:
    """Every file outside .git, with its bytes."""
    return {str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*"))
            if p.is_file() and ".git" not in p.relative_to(root).parts}


class FakePip:
    """Stands in for update._install_lock: records the refs it installed from, fails on request."""

    def __init__(self, monkeypatch, fail_for=()):
        self.calls = []
        self.fail_for = fail_for
        monkeypatch.setattr(update, "_install_lock", self)

    def __call__(self, repo, ref, python, timeout=0):
        self.calls.append(ref)
        return ref not in self.fail_for


PY = Path("python-not-used")


# -- how far behind

def test_status_counts_commits_and_the_oldest_missing(world):
    world.push({"a.txt": "1"})
    world.push({"b.txt": "2"})
    found = update.status(world.copy, fetch_first=True)
    assert found.behind == 2 and found.fetched and found.head != found.target
    assert found.oldest_missing_at is not None
    assert update.status(world.copy, fetch_first=False).behind == 2  # the same, from what was fetched


def test_the_oldest_missing_time_is_the_first_missing_commit_in_utc(world, monkeypatch):
    # UTC committer dates: newer git prints them with a trailing Z, which Python 3.10 used to choke on.
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-11-01T08:00:00+00:00")
    world.push({"a.txt": "1"})
    monkeypatch.setenv("GIT_COMMITTER_DATE", "2026-11-03T09:30:00+02:00")
    world.push({"b.txt": "2"})
    found = update.status(world.copy, fetch_first=True)
    assert found.oldest_missing_at == datetime(2026, 11, 1, 8, 0, tzinfo=timezone.utc)


def test_status_up_to_date_is_zero_not_unknown(world):
    found = update.status(world.copy, fetch_first=True)
    assert found.behind == 0 and found.oldest_missing_at is None


def test_status_is_unknown_when_nothing_can_be_read(tmp_path):
    found = update.status(tmp_path, fetch_first=True)
    assert found.behind is None and found.head is None and not found.fetched


def test_a_failed_fetch_keeps_the_old_count_but_says_it_did_not_fetch(world):
    world.push({"a.txt": "1"})
    git(world.copy, "remote", "set-url", "origin", str(world.origin) + "-gone")
    found = update.status(world.copy, fetch_first=True)
    assert found.fetched is False and found.behind == 0  # nothing fetched yet: the refs are the old ones


# -- the pre-checks: each one refuses and names its reason

def test_a_clean_copy_behind_main_may_update(world):
    world.push({"a.txt": "1"})
    world.fetch()
    assert update.precheck(world.copy) is None


def test_not_on_main_is_refused(world):
    world.push({"a.txt": "1"})
    world.fetch()
    git(world.copy, "checkout", "-q", "-b", "feature")
    assert update.precheck(world.copy) is Refusal.NOT_ON_MAIN
    git(world.copy, "checkout", "-q", "--detach")
    assert update.precheck(world.copy) is Refusal.NOT_ON_MAIN


def test_an_edited_tracked_file_is_refused(world):
    world.push({"a.txt": "1"})
    world.fetch()
    (world.copy / "README.md").write_text("mine", encoding="utf-8")
    assert update.precheck(world.copy) is Refusal.TRACKED_EDITS


def test_a_staged_change_is_refused(world):
    world.fetch()
    (world.copy / "README.md").write_text("mine", encoding="utf-8")
    git(world.copy, "add", "README.md")
    assert update.precheck(world.copy) is Refusal.TRACKED_EDITS


def test_local_commits_are_refused(world):
    world.push({"a.txt": "1"})
    commit(world.copy, {"mine.txt": "x"})
    world.fetch()
    assert update.precheck(world.copy) is Refusal.LOCAL_COMMITS


def test_a_diverged_copy_is_refused(world):
    commit(world.copy, {"mine.txt": "x"})
    world.push({"a.txt": "1"})
    world.fetch()
    assert update.precheck(world.copy) is Refusal.LOCAL_COMMITS


def test_an_untracked_folder_that_main_now_has_is_refused_and_named(world):
    """The real cause on his PC: prototypes/binance-bot is untracked there and tracked on main."""
    world.push({"prototypes/binance-bot/bot.py": "print(1)"})
    world.fetch()
    mine = world.copy / "prototypes" / "binance-bot"
    mine.mkdir(parents=True)
    (mine / "bot.py").write_text("my version", encoding="utf-8")
    assert update.precheck(world.copy) is Refusal.UNTRACKED_IN_THE_WAY
    assert update.in_the_way(world.copy) == ["prototypes"]


def test_a_file_renamed_onto_an_untracked_path_is_in_the_way(world):
    world.push({"old.txt": "same content " * 20})
    world.fetch()
    git(world.copy, "merge", "-q", "--ff-only", "origin/main")
    git(world.work, "mv", "old.txt", "new.txt")
    git(world.work, "commit", "-q", "-m", "rename")
    git(world.work, "push", "-q", "origin", "main")
    world.fetch()
    (world.copy / "new.txt").write_text("mine", encoding="utf-8")
    assert update.in_the_way(world.copy) == ["new.txt"]


def test_an_ignored_file_that_main_now_has_is_refused(world):
    (world.work / "notes.local").write_text("theirs", encoding="utf-8")  # tracked upstream despite the ignore rule
    git(world.work, "add", "-f", "notes.local")
    git(world.work, "commit", "-q", "-m", "c")
    git(world.work, "push", "-q", "origin", "main")
    world.fetch()
    (world.copy / "notes.local").write_text("mine", encoding="utf-8")
    assert update.precheck(world.copy) is Refusal.UNTRACKED_IN_THE_WAY


def test_a_file_where_main_needs_a_folder_is_refused(world):
    world.push({"tools/run.py": "x"})
    world.fetch()
    (world.copy / "tools").write_text("a file of mine", encoding="utf-8")
    assert update.precheck(world.copy) is Refusal.UNTRACKED_IN_THE_WAY


def test_untracked_files_elsewhere_do_not_block(world):
    world.push({"a.txt": "1"})
    world.fetch()
    (world.copy / "prototypes" / "x").mkdir(parents=True)
    (world.copy / "prototypes" / "x" / "mine.py").write_text("keep", encoding="utf-8")
    assert update.precheck(world.copy) is None


def test_precheck_on_a_folder_that_is_not_a_repo_is_git_failed(tmp_path):
    assert update.precheck(tmp_path) is Refusal.GIT_FAILED


def test_names_in_the_way_are_only_spoken_when_they_are_plain():
    assert update.blocking_names(["prototypes", "my files"]) == "prototypes and my files"
    assert update.blocking_names(["a;rm -rf /", "docs"]) == "docs"
    assert update.blocking_names(["a", "b", "c"]) == "a and b"


# -- apply

def test_apply_fast_forwards_and_keeps_untracked_and_ignored_files_byte_for_byte(world, monkeypatch):
    pip = FakePip(monkeypatch)
    world.push({"a.txt": "1"})
    world.push({"b.txt": "2"})
    world.fetch()
    (world.copy / "prototypes" / "x").mkdir(parents=True)
    (world.copy / "prototypes" / "x" / "mine.py").write_bytes(b"\x00keep\r\nme\xff")
    (world.copy / "secrets.local").write_bytes(b"ignored but mine")
    (world.copy / ".env").write_bytes(b"KEY=1")
    before = tree(world.copy)
    start = world.head()
    result = update.apply(world.copy, PY)
    assert result.ok and result.outcome == "updated" and world.head() != start
    assert world.head() == git(world.origin, "rev-parse", "main")
    after = tree(world.copy)
    for name, data in before.items():
        assert after[name] == data
    assert (world.copy / "b.txt").read_text(encoding="utf-8") == "2"
    assert pip.calls == []  # the lock did not change


def test_apply_with_a_dirty_tree_changes_nothing(world, monkeypatch):
    pip = FakePip(monkeypatch)
    world.push({"a.txt": "1"})
    world.fetch()
    (world.copy / "README.md").write_text("mine", encoding="utf-8")
    before, start = tree(world.copy), world.head()
    result = update.apply(world.copy, PY)
    assert result.outcome == "refused:tracked_edits" and not result.ok
    assert world.head() == start and tree(world.copy) == before and pip.calls == []


def test_apply_with_a_folder_in_the_way_changes_nothing(world, monkeypatch):
    FakePip(monkeypatch)
    world.push({"prototypes/binance-bot/bot.py": "theirs", "z.txt": "1"})
    world.fetch()
    (world.copy / "prototypes" / "binance-bot").mkdir(parents=True)
    (world.copy / "prototypes" / "binance-bot" / "bot.py").write_text("mine", encoding="utf-8")
    before, start = tree(world.copy), world.head()
    result = update.apply(world.copy, PY)
    assert result.outcome == "refused:untracked_in_the_way"
    assert world.head() == start and tree(world.copy) == before  # z.txt did not arrive either


def test_apply_reinstalls_only_when_the_lock_changed(world, monkeypatch):
    pip = FakePip(monkeypatch)
    world.push({"requirements.lock": "lock-2\n"})
    world.fetch()
    target = git(world.copy, "rev-parse", "origin/main")
    assert update.apply(world.copy, PY).outcome == "updated"
    assert pip.calls == [target]  # the new lock, once


def test_a_failed_install_puts_the_old_lock_back_and_git_has_not_moved(world, monkeypatch):
    world.push({"requirements.lock": "lock-2\n", "a.txt": "1"})
    world.fetch()
    target = git(world.copy, "rev-parse", "origin/main")
    pip = FakePip(monkeypatch, fail_for=(target,))
    start, before = world.head(), tree(world.copy)
    result = update.apply(world.copy, PY)
    assert result.outcome == "deps_failed" and result.from_sha == start[:12]
    assert pip.calls == [target, "HEAD"]  # tried the new one, then reinstalled the old one
    assert world.head() == start and tree(world.copy) == before


def test_a_failed_merge_reinstalls_the_old_lock(world, monkeypatch):
    pip = FakePip(monkeypatch)
    world.push({"requirements.lock": "lock-2\n"})
    world.fetch()
    real = update._git

    def broken(repo, *args, **kw):
        if args[:1] == ("merge",):
            return subprocess.CompletedProcess(args, 1, "", "fatal: could not merge https://user:tok@host/x.git")
        return real(repo, *args, **kw)

    monkeypatch.setattr(update, "_git", broken)
    start = world.head()
    result = update.apply(world.copy, PY)
    assert result.outcome == "merge_failed" and world.head() == start
    assert len(pip.calls) == 2 and pip.calls[1] == "HEAD"
    assert "tok" not in repr(result)  # git's text never reaches the result


def test_apply_when_already_current_is_updated_and_does_nothing(world, monkeypatch):
    pip = FakePip(monkeypatch)
    result = update.apply(world.copy, PY)
    assert result.outcome == "updated" and result.from_sha == result.to_sha and pip.calls == []


def test_apply_never_uses_a_destructive_git_command(world, monkeypatch):
    FakePip(monkeypatch)
    world.push({"a.txt": "1"})
    world.fetch()
    seen = []
    real = update._git
    monkeypatch.setattr(update, "_git", lambda repo, *a, **kw: (seen.append(a), real(repo, *a, **kw))[1])
    update.apply(world.copy, PY)
    used = {a[0] for a in seen if a}
    assert not used & {"reset", "clean", "stash", "checkout", "pull", "rebase"}
    assert ("merge", "--ff-only", "--quiet", git(world.copy, "rev-parse", "HEAD")) in seen


# -- the record

def test_the_record_keeps_numbers_and_codes_and_merges_fields(tmp_path):
    update.write_record(tmp_path, head="abc", behind=3)
    update.write_record(tmp_path, last={"from": "abc", "to": "def", "result": "deps_failed"})
    assert update.read_record(tmp_path)["behind"] == 3
    assert update.last_attempt(tmp_path)["result"] == "deps_failed"


def test_a_corrupt_record_reads_as_empty(tmp_path):
    (tmp_path / update.STATUS_FILE).write_text("{not json", encoding="utf-8")
    assert update.read_record(tmp_path) == {} and update.last_attempt(tmp_path) == {}


def test_a_failed_attempt_is_not_repeated_for_the_same_commits(tmp_path):
    status = UpdateStatus("aaa", "bbb", 3, None, datetime.now(timezone.utc), True)
    assert not update.already_failed(tmp_path, status)
    update.write_record(tmp_path, last={"from": "aaa", "to": "bbb", "result": "refused:busy"})
    assert update.already_failed(tmp_path, status)
    assert not update.already_failed(tmp_path, UpdateStatus("aaa", "ccc", 4, None, status.checked_at, True))
    update.write_record(tmp_path, last={"from": "aaa", "to": "bbb", "result": "updated"})
    assert not update.already_failed(tmp_path, status)


# -- the idle gate

class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_idle_must_last_ten_minutes_without_a_break():
    clock = Clock()
    gate = IdleGate(clock)
    assert gate.observe(True) is False
    clock.t += 599
    assert gate.observe(True) is False
    clock.t += 2
    assert gate.observe(True) is True
    assert gate.observe(False) is False  # a busy moment starts the count again
    clock.t += 599
    assert gate.observe(True) is False
    clock.t += 601
    assert gate.observe(True) is True


class Hub:
    def __init__(self, state="idle", notes=False):
        self.state, self.notes_active = state, notes


class Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def assistant(pending=False, jobs=(), routine=None):
    skills = [Obj(routine=Obj(running=lambda: routine))] if routine is not None else []
    return Obj(confirmer=Obj(pending=pending), jobs=Obj(running=lambda: list(jobs)), skills=skills)


@pytest.mark.parametrize("state,idle", [("idle", True), ("sleeping", True), ("listening", False),
                                        ("thinking", False), ("speaking", False), ("notes", False)])
def test_only_idle_and_sleeping_count(state, idle):
    assert update.is_idle(assistant(), Hub(state)) is idle


def test_a_confirm_prompt_a_job_notes_or_a_routine_keep_it_busy():
    assert update.is_idle(assistant(pending=True), Hub()) is False
    assert update.is_idle(assistant(jobs=["job"]), Hub()) is False
    assert update.is_idle(assistant(), Hub(notes=True)) is False
    assert update.is_idle(assistant(routine="a routine job"), Hub()) is False
    assert update.is_idle(assistant(), Hub()) is True


def test_what_cannot_be_read_counts_as_busy():
    broken = Obj(confirmer=Obj(pending=False), jobs=Obj(running=lambda: 1 / 0), skills=[])
    assert update.is_idle(broken, Hub()) is False


def test_check_face_false_ignores_the_face_state_only():
    assert update.is_idle(assistant(), Hub("speaking"), check_face=False) is True
    assert update.is_idle(assistant(jobs=["job"]), Hub("speaking"), check_face=False) is False

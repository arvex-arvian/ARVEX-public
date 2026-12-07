"""Runner guard (#2349): a `broken:` push and its red ticket say what the fast-failed jobs' logs show.

`broken:PRIVATE` went red on 27 Nov (#2162) and again on 2 Dec. Neither push said why, and #2162 closed without
anyone reading the failed jobs, so the second red had no cause to go on. These tests use a small copy of Gitea's
tables and job logs in a temp folder; nothing reads C:\\gitea.
"""

import functools
import importlib.util
import pathlib
import sqlite3

import pytest

OFFICE_PC = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"


def load(name):
    spec = importlib.util.spec_from_file_location(name, OFFICE_PC / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rg = load("runner_guard")
rt = load("red_tickets")
NOW = 1_000_000
DOCKER_DOWN = ("[Office CI/test] Set up job\n"
               "Cannot connect to the Docker daemon at npipe:////./pipe/dockerDesktopLinuxEngine. "
               "Is the docker daemon running?\n")
OWN_STEP = "Run ruff check .\nF401 'os' imported but unused\nFound 1 error.\n" + "\n" * 9


@pytest.fixture(autouse=True)
def no_real_drain_marks(tmp_path, monkeypatch):
    monkeypatch.setattr(rg, "MODE_STATE", tmp_path / "no_light_mode_state.json")


@pytest.fixture
def logs(tmp_path, monkeypatch):
    """Job logs live in a temp folder: read_tail's own path check and reading, not a fake."""
    folder = tmp_path / "actions_log"
    folder.mkdir()
    monkeypatch.setattr(rg.job_failures, "read_tail", functools.partial(rg.job_failures.read_tail, log_dir=str(folder)))
    return folder


def make_db(tmp_path, fails, name="PRIVATE", log_column=True):
    """One runner with `fails` jobs that failed in 10 s each in the window; fails: log file name or None each."""
    db = sqlite3.connect(tmp_path / "gitea.db")
    db.execute("create table action_runner (id int, name text, is_disabled int, last_online int, deleted int)")
    db.execute("create table action_task (id integer primary key, job_id int, runner_id int, updated int"
               + (", log_filename text)" if log_column else ")"))
    db.execute("create index IDX_action_task_updated on action_task (updated)")
    db.execute("create table action_run_job "
               "(id integer primary key, status int, started int, stopped int, created int, updated int)")
    db.execute("create index IDX_action_run_job_updated on action_run_job (updated)")
    db.execute("create table action_task_step (id integer primary key, task_id int, status int)")  # none passed
    db.execute("insert into action_runner values (1, ?, 0, ?, 0)", (name, NOW - 30))
    for n, log in enumerate(fails, 1):
        db.execute("insert into action_run_job values (?, 2, ?, ?, ?, ?)",
                   (n, NOW - 400, NOW - 390, NOW - 400, NOW - 390))  # failed after 10 s
        row = (n + 100, n, 1, NOW - 390) + ((log,) if log_column else ())
        db.execute(f"insert into action_task values ({','.join('?' * len(row))})", row)
    db.commit()
    db.close()
    return f"file:{tmp_path / 'gitea.db'}?mode=ro"


def broken(db):
    (key, text), = rg.problems(lambda m, p: [], NOW, db, paused=set(), draining=set())
    assert key == "broken:PRIVATE" and "failed" in text and "'Runner broken'" in text  # the alarm itself is unchanged
    return text


def test_a_broken_push_says_the_logs_show_docker_down(tmp_path, logs):
    (logs / "arvex").mkdir()
    for n in range(1, 4):
        (logs / "arvex" / f"{n}.log").write_text(DOCKER_DOWN, encoding="utf-8")
    (logs / "arvex" / "4.log").write_text(OWN_STEP, encoding="utf-8")
    text = broken(make_db(tmp_path, [f"arvex/{n}.log" for n in range(1, 5)]))
    assert "Logs: 3 Docker down, 1 failed in its own steps (tasks 104, 103, 102, 101)." in text


def test_logs_that_cannot_be_read_are_said_so_and_never_stop_the_alarm(tmp_path, logs):
    # no file, no name, a name that leaves the log folder: unreadable, never a guessed cause
    text = broken(make_db(tmp_path, ["arvex/gone.log", None, "../../secret.log", ""]))
    assert "Logs: 4 log unreadable (tasks 104, 103, 102, 101)." in text


def test_a_gitea_without_the_log_column_still_raises_broken(tmp_path, logs):
    text = broken(make_db(tmp_path, [None] * 4, log_column=False))
    assert "Logs: 4 log unreadable" in text


def test_a_read_error_on_one_log_counts_it_unreadable_and_reads_the_rest(tmp_path, monkeypatch):
    def read_tail(name):
        if name == "a.log":
            raise ValueError("path is on mount 'C:', start on mount 'D:'")  # os.path.commonpath across drives
        return DOCKER_DOWN

    monkeypatch.setattr(rg.job_failures, "read_tail", read_tail)
    text = broken(make_db(tmp_path, ["a.log", "b.log", "c.log", "d.log"]))
    assert "Logs: 3 Docker down, 1 log unreadable" in text


def test_at_most_logs_read_logs_are_read_and_the_rest_are_counted(tmp_path, monkeypatch):
    read = []
    monkeypatch.setattr(rg.job_failures, "read_tail", lambda name: read.append(name) or DOCKER_DOWN)
    text = broken(make_db(tmp_path, [f"{n}.log" for n in range(1, rg.LOGS_READ + 4)]))
    assert len(read) == rg.LOGS_READ
    assert f"Logs: {rg.LOGS_READ} Docker down (tasks {rg.LOGS_READ + 103}, " in text and " and 3 more)." in text
    assert f"failed {rg.LOGS_READ + 3} jobs" in text


def test_the_newest_logs_are_read_so_a_changed_cause_is_said_as_it_is_now(tmp_path, monkeypatch):
    # the 3 oldest jobs failed in their own steps, then Docker went down: the push names Docker, not the old cause
    monkeypatch.setattr(rg.job_failures, "read_tail", lambda name: OWN_STEP if name == "own.log" else DOCKER_DOWN)
    text = broken(make_db(tmp_path, ["own.log"] * 3 + ["docker.log"] * rg.LOGS_READ))
    assert f"Logs: {rg.LOGS_READ} Docker down (tasks {rg.LOGS_READ + 103}, " in text and " and 3 more)." in text
    assert "own steps" not in text


def test_without_job_failures_on_the_pc_the_push_says_the_logs_were_not_read(tmp_path, monkeypatch):
    monkeypatch.setattr(rg, "job_failures", None)
    assert "Logs not read" in broken(make_db(tmp_path, ["a.log"] * 4))


def test_the_red_ticket_says_what_the_broken_runners_logs_show(tmp_path, monkeypatch):
    monkeypatch.setattr(rg.job_failures, "read_tail", lambda name: DOCKER_DOWN)
    state, pushed = {}, []
    db = make_db(tmp_path, ["a.log"] * 4)
    sent = rg.check(lambda m, p: [], lambda title, text: pushed.append(text), lambda line: None, state, NOW, db)
    assert sent == ["broken:PRIVATE"] and "4 Docker down" in pushed[0]
    seen = rt.causes(state, NOW, disk=False)["runner:broken:PRIVATE"]
    assert seen.startswith("Runner guard: broken:PRIVATE. Runner PRIVATE failed 4 jobs") and "4 Docker down" in seen
    assert "What it saw: " + seen in rt.body_of("runner:broken:PRIVATE", seen, NOW, None)


def test_a_round_with_no_broken_runner_leaves_no_old_logs_on_the_ticket(tmp_path):
    state = {"runner_why": {"broken:PRIVATE": "old"}}
    rg.check(lambda m, p: [], lambda *a: None, lambda line: None, state, NOW, make_db(tmp_path, []))
    assert state["runner_why"] == {}
    state.update(runner_now=["offline:DILSHAN-3"])
    assert rt.causes(state, NOW, disk=False) == {"runner:offline:DILSHAN-3": "Runner guard: offline:DILSHAN-3."}

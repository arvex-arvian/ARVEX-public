"""The 27 Nov office guards, now in the repo (#2137): the idle guard, the CI retry and the Docker restart. Nothing here
talks to Gitea, ntfy or Docker: every call is a fake."""

import datetime as dt
import importlib.util
import pathlib
import sys

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE))


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_27nov", OFFICE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


idle_guard, ci_retry, docker_guard = load("idle_guard"), load("ci_retry"), load("docker_guard")
NOW = 1_800_000_000.0


def iso(seconds_ago):
    return dt.datetime.fromtimestamp(NOW - seconds_ago, dt.timezone.utc).isoformat()


# ------------------------------------------------------------------ idle guard

def issue(n, *names):
    return {"number": n, "labels": [{"name": x, "id": k} for k, x in enumerate(names)]}


def test_refill_releases_only_free_failed_tickets_once():
    queue = [issue(10, "office-queue", "office-failed", "office-retried"), issue(11, "office-failed", "blocked"),
             issue(1280, "office-failed"),issue(12, "office-queue"), issue(13, "office-failed")]
    calls = []

    def call(method, path, body=None):
        calls.append((method, path))
        if path.startswith("/pulls"):
            return [{"body": "Part of #13"}]
        return queue if method == "GET" else None

    st = {}
    assert idle_guard.refill(call, lambda m: None, st) == [10]
    deletes = [c for c in calls if c[0] == "DELETE"]
    assert deletes == [("DELETE", "/issues/10/labels/1"), ("DELETE", "/issues/10/labels/2")]
    assert idle_guard.refill(call, lambda m: None, st) == []  # each ticket once, ever


def test_running_jobs_of_any_kind_mean_busy():
    runs = [{"workflow_id": "ci.yml", "status": "running", "name": "test"}]
    assert idle_guard.last_work(runs, NOW) == NOW  # tests fill the slots too: not an idle office
    done = [{"workflow_id": "office.yml", "status": "success", "name": "build", "updated_at": iso(600)},
            {"workflow_id": "office-revise.yml", "status": "success", "name": "find", "updated_at": iso(60)},
            {"workflow_id": "office-review-pr.yml", "status": "success", "name": "approver", "updated_at": iso(300)}]
    assert idle_guard.last_work(done, NOW) == NOW - 300  # revise's "find" is an empty check, not work
    assert idle_guard.last_work([], NOW) is None


def test_gitea_times_with_z_and_runs_without_a_time_are_read():
    runs = [{"workflow_id": "office.yml", "status": "success", "name": "build", "updated_at": "2027-01-15T08:00:00Z"},
            {"workflow_id": "office.yml", "status": "success", "name": "build"}]
    assert idle_guard.last_work(runs, NOW) == dt.datetime(2027, 1, 15, 8, tzinfo=dt.timezone.utc).timestamp()


def test_a_ticket_named_by_any_closing_word_in_an_open_pr_is_not_released():
    queue = [issue(n, "office-queue", "office-failed") for n in (20, 21, 22, 23)]

    def call(method, path, body=None):
        if path.startswith("/pulls"):
            return [{"body": "Fixes #20"}, {"body": "close #21\nResolves #22"}]
        return queue if method == "GET" else None

    assert idle_guard.refill(call, lambda m: None, {}) == [23]


def guard_round(state, runs, now, pushes, may_run=(True, "")):
    def call(method, path, body=None):
        if path.startswith("/actions/tasks"):
            return {"workflow_runs": runs if "page=1" in path else []}
        return []

    return idle_guard.check(call, lambda m: None, state, lambda title, body: pushes.append(body), now=now,
                            may_run=lambda log: may_run)


def test_an_office_the_docker_guard_paused_is_not_idle():
    state, pushes = {}, []
    work = [{"workflow_id": "office.yml", "status": "success", "name": "build", "updated_at": iso(0)}]
    paused = (False, "docker guard paused (guard)")
    assert guard_round(state, work, NOW, pushes) is False
    assert guard_round(state, [], NOW + 60 * 60, pushes, paused) is False  # an hour paused: no push, no release
    assert guard_round(state, [], NOW + 80 * 60, pushes) is False  # back on 20 min ago: the 30 minutes start over
    assert guard_round(state, [], NOW + 91 * 60, pushes) is True and "31 minutes" in pushes[0]


def test_the_push_comes_after_30_idle_minutes_and_repeats_every_2_hours():
    state, pushes = {}, []
    work = [{"workflow_id": "office.yml", "status": "success", "name": "build", "updated_at": iso(0)}]
    assert guard_round(state, work, NOW, pushes) is False
    assert guard_round(state, [], NOW + 29 * 60, pushes) is False
    assert guard_round(state, [], NOW + 31 * 60, pushes) is True and "31 minutes" in pushes[0]
    assert guard_round(state, [], NOW + 90 * 60, pushes) is False  # within REPEAT
    assert guard_round(state, [], NOW + 31 * 60 + idle_guard.REPEAT, pushes) is True
    assert len(pushes) == 2


# ------------------------------------------------------------------ CI retry

def test_ci_retry_only_for_machine_errors_and_once():
    posts = []

    def call(method, path, body=None):
        if method == "POST":
            posts.append(path)
            return None
        if path.startswith("/pulls"):
            return [{"number": 1, "head": {"sha": "a"}}]
        return {"statuses": [
            {"context": "CI / test (3.12)", "status": "failure", "target_url": "/x/actions/runs/5/jobs/50"},
            {"context": "CI / test (3.11)", "status": "failure", "target_url": "/x/actions/runs/6/jobs/60"},
            {"context": "Office / build", "status": "failure", "target_url": "/x/actions/runs/7/jobs/70"}]}

    logs = {50: "t ##[error]context deadline exceeded", 60: "FAILED tests/test_a.py ##[error]exit code 1"}
    state = {}
    assert ci_retry.check(call, lambda m: None, state, read=logs.get) == [5]
    assert ci_retry.check(call, lambda m: None, state, read=logs.get) == []
    assert posts == ["/actions/runs/5/rerun-failed-jobs"]
    assert state["ci_retry_read"] == [50, 60]  # the real failure's log was read once too, not every round


def test_ci_retry_reads_at_most_three_logs_a_round_and_none_past_the_budget():
    def call(method, path, body=None):
        if path.startswith("/pulls"):
            return [{"number": n, "head": {"sha": str(n)}} for n in range(1, 6)]
        n = path.split("/")[2]
        return {"statuses": [{"context": "CI / test", "status": "failure", "target_url": f"/runs/{n}/jobs/{n}0"}]}

    reads, state = [], {}
    read = lambda job: reads.append(job) or "##[error]exit code 1"  # noqa: E731
    ci_retry.check(call, lambda m: None, state, read=read)
    assert reads == [10, 20, 30]
    ci_retry.check(call, lambda m: None, state, read=read, out_of_time=lambda: True)
    assert reads == [10, 20, 30]
    ci_retry.check(call, lambda m: None, state, read=read)
    assert reads == [10, 20, 30, 40, 50]


def test_machine_errors_must_be_on_an_error_line():
    assert ci_retry.machine_killed("##[error]Error response from daemon: no such container")
    assert not ci_retry.machine_killed("a test printed context deadline exceeded\n##[error]exit code 1")


def test_importing_ci_retry_reads_no_token():
    assert "import_bundles" not in vars(ci_retry)  # it reads the bot token when imported: only job_log imports it


# ------------------------------------------------------------------ Docker restart

def test_docker_still_down_is_restarted_once_per_gap(monkeypatch):
    saved, restarts = {"paused_by": "guard", "since": 0}, []
    monkeypatch.setattr(docker_guard, "load", lambda *a, **k: dict(saved))
    monkeypatch.setattr(docker_guard, "save", lambda st, log=None: (saved.clear(), saved.update(st)) and False or True)
    monkeypatch.setattr(docker_guard, "restart_docker", lambda: restarts.append(1))

    def round_at(now):
        return docker_guard.check(None, None, lambda m: None, now=now, look=lambda: "dead")

    assert round_at(600) == "waiting" and not restarts
    round_at(1800)
    round_at(2400)
    assert len(restarts) == 1 and saved["restarted"] == 1800
    round_at(1800 + docker_guard.RESTART_GAP)
    assert len(restarts) == 2


def test_a_new_pause_restarts_docker(monkeypatch):
    saved, restarts, logs = {"first_dead": 1}, [], []
    monkeypatch.setattr(docker_guard, "load", lambda *a, **k: dict(saved))
    monkeypatch.setattr(docker_guard, "save", lambda st, log=None: (saved.clear(), saved.update(st)) and False or True)
    monkeypatch.setattr(docker_guard, "restart_docker", lambda: restarts.append(1))
    monkeypatch.setattr(docker_guard, "stop_runners", lambda run_task, log: ["DILSHAN-2"])
    result = docker_guard.check(None, lambda t, b: None, logs.append, now=10_000, look=lambda: "dead")
    assert result == "paused" and restarts == [1] and "asked Docker Desktop to restart" in logs[-1]


def test_an_unsaved_pause_does_not_restart_docker(monkeypatch):
    restarts = []
    monkeypatch.setattr(docker_guard, "load", lambda *a, **k: {"first_dead": 1})
    monkeypatch.setattr(docker_guard, "save", lambda st, log=None: False)  # a full disk
    monkeypatch.setattr(docker_guard, "restart_docker", lambda: restarts.append(1))
    monkeypatch.setattr(docker_guard, "stop_runners", lambda run_task, log: ["DILSHAN-2"])
    result = docker_guard.check(None, lambda t, b: None, lambda m: None, now=10_000, look=lambda: "dead")
    assert result == "paused" and restarts == []  # the next round pauses again: it must not restart every round


def test_a_failed_restart_is_logged_not_raised(monkeypatch):
    logs = []

    def broken():
        raise OSError("no docker")

    monkeypatch.setattr(docker_guard, "restart_docker", broken)
    docker_guard.docker_pause.restart(docker_guard.LIVE, logs.append)
    assert logs == ["DOCKER GUARD could not restart Docker Desktop: OSError"]


def test_no_real_docker_restart_under_tests():
    import docker_restart

    try:
        docker_restart.restart_docker()
    except OSError as err:
        assert "under tests" in str(err)
    else:
        raise AssertionError("restart_docker ran for real under pytest")

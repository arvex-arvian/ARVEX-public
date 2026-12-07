"""Docker guard (#1533): no real Docker, no scheduled tasks, no Gitea."""

import importlib.util
import pathlib
import sqlite3

import pytest

spec = importlib.util.spec_from_file_location(
    "docker_guard", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "docker_guard.py")
dg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dg)

NOW = 1_000_000
R2, R3 = "ARVEX runner 2", "ARVEX runner 3"
# #1687: a pause disables the tasks after stopping them; every start enables them first
STOPPED = [("/End", R2), ("/End", R3), ("/DISABLE", R2), ("/DISABLE", R3)]
STARTED = [("/ENABLE", R2), ("/ENABLE", R3), ("/Run", R2), ("/Run", R3)]


@pytest.fixture(autouse=True)
def no_real_docker_restart(monkeypatch):
    """#2137: a pause asks Docker Desktop to restart; a test must never run the real `docker desktop restart`."""
    restarts = []
    monkeypatch.setattr(dg, "restart_docker", lambda: restarts.append(1))
    return restarts


@pytest.fixture(autouse=True)
def no_real_runner_list(monkeypatch):
    """#2387: the "still paused" push asks which runners run; a test never lists real processes. Default: none."""
    seen = {"up": [], "drains": {}, "off": []}
    monkeypatch.setattr(dg, "runners_up", lambda: seen["up"])
    monkeypatch.setattr(dg, "drain_marks", lambda now: seen["drains"])
    monkeypatch.setattr(dg, "tasks_off", lambda: seen["off"])
    return seen


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    monkeypatch.setattr(dg, "STATE", tmp_path / "state.json")
    path = tmp_path / "gitea.db"
    db = sqlite3.connect(path)
    db.execute("create table action_runner (id int, name text, deleted int)")
    db.execute("create table action_run (id int, workflow_id text, event text, commit_sha text, status int)")
    db.execute("create table action_run_job (id int, run_id int, status int, stopped int)")
    db.execute("create table action_task (id int, job_id int, runner_id int, status int)")
    db.executemany("insert into action_runner values (?,?,0)", [(2, "DILSHAN-2"), (3, "DILSHAN-3"), (4, "PRIVATE")])
    runs = [
        (10, "ci.yml", "pull_request", "open1", 2),               # PR still at this head: re-run
        (11, "publish-release.yml", "workflow_run", "main1", 2),  # a release: never re-run
        (12, "ci.yml", "pull_request", "gone", 2),                # PR head moved: skip
        (13, "conflict-check.yml", "pull_request", "open1", 2),   # a later run passed (14): skip
        (14, "conflict-check.yml", "pull_request", "open1", 1),
        (15, "ci.yml", "pull_request", "open1", 2),               # failed on PRIVATE, not this laptop: skip
        (16, "ci.yml", "pull_request", "open1", 2),               # failed long before the outage: skip
        (17, "lint.yml", "pull_request", "open1", 2),             # failed a round before the first refusal: re-run
    ]
    db.executemany("insert into action_run values (?,?,?,?,?)", runs)
    for rid, *_ in runs:
        stopped = {16: NOW - 7200, 17: NOW - 600}.get(rid, NOW + 60)
        db.execute("insert into action_run_job values (?,?,?,?)", (rid, rid, 2 if rid != 14 else 1, stopped))
        db.execute("insert into action_task values (?,?,?,1)", (rid, rid, 4 if rid == 15 else 2))
    db.commit()
    return f"file:{path}?mode=ro"


class Fake:
    def __init__(self, gitea_down=False, post_fails=(), tasks_fail=False):
        self.pushed, self.logs, self.posted, self.tasks = [], [], [], []
        self.gitea_down, self.post_fails, self.tasks_fail = gitea_down, post_fails, tasks_fail

    def call(self, method, path, body=None):
        if self.gitea_down:
            raise TimeoutError("gitea timed out")
        if method == "POST":
            if path in self.post_fails:
                raise RuntimeError("403")
            self.posted.append(path)
            return {}
        return [{"head": {"sha": "open1"}}]

    def task(self, action, name):
        self.tasks.append((action, name))
        return not self.tasks_fail


class FakeDocker:
    """Job containers and networks by name. A network has the containers of its task attached."""

    def __init__(self, containers=(), networks=(), fail=(), slow=()):
        self.containers, self.networks = list(containers), list(networks)
        self.fail, self.slow, self.calls = set(fail), set(slow), []

    def __call__(self, args):
        self.calls.append(args)
        name = args[2]  # rm -f NAME, network rm NAME, network inspect NAME (and --filter for the lists)
        if name in self.slow or " ".join(args[:2]) in self.slow:  # a name, or a command such as "network ls"
            raise dg.DockerError("no answer in 30 s", slow=True)
        if name in self.fail:
            raise dg.DockerError("exit 1: refused")
        if args == dg.LIST_CONTAINERS:
            return "\n".join(self.containers + ["arvex-dev"]) + "\n"
        if args == dg.LIST_NETWORKS:
            return "\n".join(self.networks) + "\n"
        if args[:2] == ["network", "inspect"]:
            return f"{sum(dg.task_id(c) == dg.task_id(name) for c in self.containers)}\n"
        if args[:2] == ["network", "rm"]:
            self.networks.remove(name)
        elif args[:2] == ["rm", "-f"]:
            self.containers.remove(name)
        return ""

    def removed(self):
        return [a for a in self.calls if a[0] == "rm" or a[:2] == ["network", "rm"]]


def run(fake, db_path, state, now=NOW, docker=None):
    return dg.check(fake.call, lambda t, m: fake.pushed.append(m), fake.logs.append, now=now,
                    look=lambda: state, db_path=db_path, run_task=fake.task, run_docker=docker or FakeDocker())


def test_docker_working_does_nothing(db_path):
    fake = Fake()
    assert run(fake, db_path, "ok") == "" and not fake.tasks and not fake.pushed


def test_a_slow_docker_never_pauses_the_office(db_path):
    # #1541: at 7:57pm on 11 Nov two 30 s timeouts paused the office while Docker was only busy
    fake = Fake()
    for minutes in (0, 10, 20, 30):
        assert run(fake, db_path, "slow", now=NOW + minutes * 60) == ""
    assert not fake.tasks and not fake.pushed


def test_one_refusal_waits_for_a_second_round(db_path):
    fake = Fake()
    assert run(fake, db_path, "dead") == "seen"
    assert run(fake, db_path, "dead", now=NOW + 60) == "seen" and not fake.tasks and not fake.pushed


def test_an_answer_in_between_clears_a_refusal(db_path):
    fake = Fake()
    run(fake, db_path, "dead")
    assert run(fake, db_path, "slow", now=NOW + 600) == "" and dg.load() == {}
    assert run(fake, db_path, "dead", now=NOW + 1200) == "seen" and not fake.tasks


def pause_now(fake, db_path):
    run(fake, db_path, "dead")
    return run(fake, db_path, "dead", now=NOW + 540)  # rounds were about 9 minutes apart on 11 Nov (#1541)


def test_a_pause_survives_a_state_file_a_full_disk_zeroed(db_path):
    # #1647: an empty file read as "not paused" would never start the runners again
    fake = Fake()
    assert pause_now(fake, db_path) == "paused"
    dg.STATE.write_text("", encoding="utf-8")
    assert run(fake, db_path, "ok", now=NOW + 1200) == "resumed"
    assert fake.tasks[-2:] == [("/Run", "ARVEX runner 2"), ("/Run", "ARVEX runner 3")]
    assert any("unreadable" in line for line in fake.logs) and dg.load() == {}


def test_a_pause_survives_a_zeroed_state_file_while_docker_is_still_dead(db_path):
    # QA on #1649: the round after the recovery saves nothing ("waiting"), so the round after that reads the `.bak`
    fake = Fake()
    assert pause_now(fake, db_path) == "paused"
    dg.STATE.write_text("", encoding="utf-8")
    assert run(fake, db_path, "dead", now=NOW + 1200) == "waiting"
    assert run(fake, db_path, "dead", now=NOW + 1800) == "waiting"
    assert run(fake, db_path, "ok", now=NOW + 2400) == "resumed"
    assert fake.tasks[-2:] == [("/Run", "ARVEX runner 2"), ("/Run", "ARVEX runner 3")]


def test_docker_still_refusing_5_minutes_later_stops_the_runners_once(db_path):
    fake = Fake()
    assert pause_now(fake, db_path) == "paused"
    assert fake.tasks == STOPPED and len(fake.pushed) == 1
    assert run(fake, db_path, "dead", now=NOW + 1200) == "waiting" and len(fake.pushed) == 1
    assert run(fake, db_path, "slow", now=NOW + 1800) == "waiting" and len(fake.pushed) == 1


def test_docker_back_starts_the_runners_and_reruns_only_check_jobs(db_path):
    fake = Fake()
    pause_now(fake, db_path)
    fake.tasks.clear()
    assert run(fake, db_path, "ok", now=NOW + 1200) == "resumed"
    assert fake.tasks == STARTED
    # run 17 failed 10 minutes before the first refusal: the window starts at the refusal, not the pause
    assert fake.posted == ["/actions/runs/10/rerun-failed-jobs", "/actions/runs/17/rerun-failed-jobs"]
    assert dg.load() == {} and len(fake.pushed) == 2 and "2 failed check run(s)" in fake.pushed[-1]


def test_gitea_failing_on_resume_still_ends_the_pause_and_pushes(db_path):
    fake = Fake()
    pause_now(fake, db_path)
    fake.gitea_down = True
    assert run(fake, db_path, "ok", now=NOW + 1200) == "resumed"
    assert dg.load() == {} and "not re-run" in fake.pushed[-1] and "TimeoutError" in fake.pushed[-1]
    fake.tasks.clear()
    assert run(fake, db_path, "ok", now=NOW + 1800) == "" and not fake.tasks and len(fake.pushed) == 2


def test_a_rerun_that_fails_is_reported(db_path):
    fake = Fake(post_fails={"/actions/runs/17/rerun-failed-jobs"})
    pause_now(fake, db_path)
    run(fake, db_path, "ok", now=NOW + 1200)
    assert fake.posted == ["/actions/runs/10/rerun-failed-jobs"]
    assert "1 failed check run(s) started again, 1 could not be re-run (runs 17)" in fake.pushed[-1]


def test_runners_that_cannot_be_stopped_raise_one_alarm_and_no_pause(db_path):
    fake = Fake(tasks_fail=True)
    assert pause_now(fake, db_path) == "stop failed"
    assert "paused_by" not in dg.load() and len(fake.pushed) == 1 and "could not be stopped" in fake.pushed[0]
    assert run(fake, db_path, "dead", now=NOW + 1080) == "stop failed" and len(fake.pushed) == 1
    fake.tasks_fail = False
    assert run(fake, db_path, "dead", now=NOW + 1620) == "paused" and len(fake.pushed) == 2


def test_a_planned_pause_waits_for_resume_even_when_docker_works(db_path):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"]})
    fake = Fake()
    assert run(fake, db_path, "ok") == "waiting" and not fake.tasks and not fake.posted and not fake.pushed


def plan_round(fake, db_path, state, now, free=100.0, launched=None):
    return dg.check(fake.call, lambda t, m: fake.pushed.append(m), fake.logs.append, now=now, look=lambda: state,
                    db_path=db_path, run_task=fake.task, run_docker=FakeDocker(), free_disk=lambda: free,
                    launch_docker=lambda: (launched.append(1) if launched is not None else None) or True)


@pytest.mark.parametrize("state", ["ok", "dead", "slow"])
def test_a_planned_pause_under_60_minutes_does_nothing(db_path, state):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"]})
    fake = Fake()
    assert plan_round(fake, db_path, state, NOW + dg.REMIND - 1) == "waiting"
    assert not fake.pushed and not fake.tasks and dg.load()["paused_by"] == "plan"


def test_a_forgotten_planned_pause_pushes_once_at_60_minutes_even_with_docker_down(db_path):
    # #1650: on 14 Nov Docker was down, so the old reminder (3 h, only while Docker worked) never came
    assert dg.REMIND == 60 * 60 and dg.EXPIRE == 2 * 60 * 60
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"]})
    fake = Fake()
    assert plan_round(fake, db_path, "dead", NOW + dg.REMIND) == "waiting" and len(fake.pushed) == 1
    assert "planned pause for 1.0 hours" in fake.pushed[0]
    for minutes in (70, 90, 119):
        assert plan_round(fake, db_path, "dead", NOW + minutes * 60) == "waiting"
    assert len(fake.pushed) == 1 and not fake.tasks and dg.load()["paused_by"] == "plan"


def test_a_planned_pause_ends_at_2_hours_when_docker_works(db_path):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"], "reminded": True})
    fake = Fake()
    assert plan_round(fake, db_path, "ok", NOW + dg.EXPIRE) == "expired"
    assert fake.tasks == STARTED and dg.load() == {}
    assert len(fake.pushed) == 1 and "Runners DILSHAN-2, DILSHAN-3 started." in fake.pushed[0]
    assert plan_round(fake, db_path, "ok", NOW + dg.EXPIRE + 600) == "" and len(fake.pushed) == 1


def test_an_expired_planned_pause_with_docker_down_starts_docker_and_waits_for_it(db_path):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"], "reminded": True})
    fake, launched = Fake(), []
    assert plan_round(fake, db_path, "dead", NOW + dg.EXPIRE, launched=launched) == "expired"
    assert launched == [1] and not fake.tasks and dg.load()["paused_by"] == "guard"
    assert len(fake.pushed) == 1 and "I started Docker Desktop" in fake.pushed[0]
    assert plan_round(fake, db_path, "dead", NOW + dg.EXPIRE + 600) == "waiting" and not fake.tasks
    assert plan_round(fake, db_path, "ok", NOW + dg.EXPIRE + 1200) == "resumed"  # the guard's own path
    assert fake.tasks == STARTED and dg.load() == {}


def test_an_expired_planned_pause_on_a_low_disk_pushes_once_and_stays(db_path):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"], "reminded": True})
    fake = Fake()
    assert plan_round(fake, db_path, "ok", NOW + dg.EXPIRE, free=8.0) == "waiting"
    assert plan_round(fake, db_path, "ok", NOW + dg.EXPIRE + 600, free=8.0) == "waiting"
    assert len(fake.pushed) == 1 and "only 8 GB is free" in fake.pushed[0]
    assert not fake.tasks and dg.load()["paused_by"] == "plan"
    assert plan_round(fake, db_path, "ok", NOW + dg.EXPIRE + 1200, free=40.0) == "expired"  # space freed
    assert fake.tasks == STARTED and dg.load() == {}


def test_a_reminder_that_cannot_be_saved_is_not_pushed_every_round(db_path, monkeypatch):
    # #1652 review: on a full disk (#1647) "reminded" never sticks; a push per round would follow from 60 minutes on
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"]})
    monkeypatch.setattr(dg.state_file, "save", lambda *a, **k: False)
    fake = Fake()
    for minutes in (60, 70, 80):
        assert plan_round(fake, db_path, "dead", NOW + minutes * 60) == "waiting"
    for minutes in (120, 130):
        assert plan_round(fake, db_path, "ok", NOW + minutes * 60, free=2.0) == "waiting"
    assert not fake.pushed and dg.load()["paused_by"] == "plan"
    assert any("not saved" in m for m in fake.logs)


def test_an_expired_pause_that_cannot_be_cleared_is_not_pushed_every_round(db_path, monkeypatch):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2"], "reminded": True})
    monkeypatch.setattr(dg.state_file, "save", lambda *a, **k: False)
    fake = Fake()
    for minutes in (120, 130):
        assert plan_round(fake, db_path, "ok", NOW + minutes * 60) == "waiting"  # #1687: no start while it is saved
        assert plan_round(fake, db_path, "dead", NOW + minutes * 60 + 1) == "expired"
    assert not fake.pushed and not fake.tasks  # a wrapper would read the pause and skip, so nothing is started


def test_a_slow_docker_at_2_hours_is_called_busy_not_down(db_path):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2"], "reminded": True})
    fake, launched = Fake(), []
    assert plan_round(fake, db_path, "slow", NOW + dg.EXPIRE, launched=launched) == "expired"
    assert not launched and dg.load()["paused_by"] == "guard"
    assert "Docker is slow to answer" in fake.pushed[0] and "isn't working" not in fake.pushed[0]


def test_an_unknown_free_space_does_not_keep_the_pause(db_path):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2"], "reminded": True})
    fake = Fake()
    assert plan_round(fake, db_path, "ok", NOW + dg.EXPIRE, free=None) == "expired" and dg.load() == {}


def test_start_docker_goes_through_explorer_and_ignores_its_exit_code(monkeypatch):
    seen = []
    monkeypatch.setattr(dg.subprocess, "run", lambda cmd, **k: seen.append(cmd) or
                        dg.subprocess.CompletedProcess(cmd, 1, b"", b""))
    assert dg.start_docker() is True and seen == [["explorer.exe", dg.DOCKER_DESKTOP]]

    def missing(cmd, **k):
        raise FileNotFoundError

    monkeypatch.setattr(dg.subprocess, "run", missing)
    assert dg.start_docker() is False


def test_pause_stops_the_runners_and_records_a_planned_pause(db_path, monkeypatch, capsys):
    monkeypatch.setattr(dg, "WAIT_IDLE", 0)
    db = sqlite3.connect(db_path.replace("?mode=ro", ""), uri=True)
    db.execute("insert into action_task values (99, 99, 2, 6)")
    db.commit()
    fake = Fake()
    dg.pause(db_path, run_task=fake.task)
    assert fake.tasks == STOPPED
    assert dg.load()["paused_by"] == "plan" and "1 job(s) were still running" in capsys.readouterr().out


def test_pause_on_a_full_disk_says_the_pause_was_not_saved(db_path, monkeypatch, capsys):
    # code-reviewer on #1649: stopped runners with no saved pause are never started again by the guard
    monkeypatch.setattr(dg, "WAIT_IDLE", 0)
    monkeypatch.setattr(dg.state_file, "save", lambda *a, **k: False)
    with pytest.raises(SystemExit):
        dg.pause(db_path, run_task=Fake().task)
    out = capsys.readouterr().out
    assert "not saved" in out and "Paused:" not in out


def test_pause_that_cannot_stop_the_runners_records_nothing(db_path):
    with pytest.raises(SystemExit):
        dg.pause(db_path, run_task=Fake(tasks_fail=True).task)
    assert dg.load() == {}


def test_resume_refuses_while_docker_is_down(db_path):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"]})
    fake = Fake()
    with pytest.raises(SystemExit):
        dg.resume(fake.call, db_path, look=lambda: "dead", run_task=fake.task)
    assert not fake.tasks and dg.load()["paused_by"] == "plan"


def test_resume_starts_the_runners_and_reports_reruns(db_path, capsys):
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2", "DILSHAN-3"]})
    fake = Fake(post_fails={"/actions/runs/17/rerun-failed-jobs"})
    dg.resume(fake.call, db_path, look=lambda: "ok", run_task=fake.task)
    assert fake.tasks == STARTED and dg.load() == {}
    assert "1 could not be re-run (runs 17)" in capsys.readouterr().out


def test_busy_counts_running_jobs_on_this_laptop_only(db_path):
    db = sqlite3.connect(db_path.replace("?mode=ro", ""), uri=True)
    db.execute("insert into action_task values (99, 99, 2, 6)")
    db.execute("insert into action_task values (98, 98, 4, 6)")
    db.commit()
    assert dg.busy(sqlite3.connect(db_path, uri=True)) == 1


# #1337: leftover job containers and networks, and the network alarm

def job(task, network=False):
    return f"GITEA-ACTIONS-TASK-{task}_WORKFLOW-CI_JOB-test" + ("-network" if network else "")


@pytest.fixture
def tasks_db(tmp_path, monkeypatch):
    """Tasks 1 and 7 ended 20 minutes ago (failed, cancelled), 2 is running, 3 ended 5 minutes ago, 4 is unknown."""
    monkeypatch.setattr(dg, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(dg, "NET_STATE", tmp_path / "networks.json")
    path = tmp_path / "gitea.db"
    db = sqlite3.connect(path)
    db.execute("create table action_task (id int, job_id int, runner_id int, status int, stopped int)")
    db.executemany("insert into action_task values (?,?,2,?,?)",
                   [(1, 1, 2, NOW - 1200), (7, 7, 3, NOW - 1200), (2, 2, 6, 0), (3, 3, 1, NOW - 300)])
    for i in range(100, 140):
        db.execute("insert into action_task values (?,?,2,1,?)", (i, i, NOW - 3600))
    db.commit()
    return f"file:{path}?mode=ro"


def networks_round(fake, db_path, docker, now=NOW, state="ok"):
    return run(fake, db_path, state, now=now, docker=docker)


def test_only_leftovers_of_tasks_that_ended_10_minutes_ago_are_removed(tasks_db):
    odd = ["GITEA-ACTIONS-TASK-x_WORKFLOW-CI", "GITEA-ACTIONS-TASK-5x", "GITEA-ACTIONS-TASK-"]
    docker = FakeDocker(containers=[job(t) for t in (1, 2, 3, 4, 7)] + odd,
                        networks=[job(t, True) for t in (1, 2, 3, 4, 7)] + odd)
    fake = Fake()
    assert networks_round(fake, tasks_db, docker) == ""
    assert docker.removed() == [["rm", "-f", job(1)], ["rm", "-f", job(7)],
                                ["network", "rm", job(1, True)], ["network", "rm", job(7, True)]]
    assert f"DOCKER GUARD removed leftover container {job(1)} (its task ended)" in fake.logs
    assert f"DOCKER GUARD removed leftover network {job(7, True)} (its task ended)" in fake.logs
    assert sorted(docker.containers) == sorted([job(t) for t in (2, 3, 4)] + odd) and not fake.pushed


def test_names_that_are_not_gitea_jobs_are_never_touched(tasks_db):
    # `docker network ls --filter name=` matches anywhere in the name, so the guard checks the start itself
    docker = FakeDocker(networks=["bridge", "host", "none", "my-GITEA-ACTIONS-TASK-1-net"] + [job(1, True)])
    networks_round(Fake(), tasks_db, docker)
    assert docker.removed() == [["network", "rm", job(1, True)]]
    assert all(a[2] in (job(1, True), "--filter") for a in docker.calls)


def test_a_network_with_a_container_still_attached_is_left(tasks_db):
    docker = FakeDocker(containers=[job(1)], networks=[job(1, True)], fail={job(1)})
    fake = Fake()
    networks_round(fake, tasks_db, docker)
    assert docker.removed() == [["rm", "-f", job(1)]] and docker.networks == [job(1, True)]
    assert f"DOCKER GUARD could not remove container {job(1)}: exit 1: refused" in fake.logs
    assert f"DOCKER GUARD left network {job(1, True)}: 1 container(s) attached" in fake.logs


def test_at_most_20_removals_a_round(tasks_db):
    docker = FakeDocker(containers=[job(t) for t in range(100, 130)], networks=[job(t, True) for t in range(100, 130)])
    networks_round(Fake(), tasks_db, docker)
    assert len(docker.removed()) == 20 and all(a[0] == "rm" for a in docker.removed())
    networks_round(Fake(), tasks_db, docker, now=NOW + 540)
    assert len(docker.removed()) == 40 and len(docker.containers) == 0 and len(docker.networks) == 20


def test_a_slow_docker_call_ends_the_cleanup_for_this_round(tasks_db):
    docker = FakeDocker(containers=[job(1), job(7)], networks=[job(1, True), job(7, True)], slow={job(1)})
    fake = Fake()
    assert networks_round(fake, tasks_db, docker) == ""
    assert docker.removed() == [["rm", "-f", job(1)]]
    assert f"DOCKER GUARD could not remove container {job(1)}: no answer in 30 s" in fake.logs


def test_listing_networks_failing_is_logged_and_the_round_goes_on(tasks_db):
    docker = FakeDocker(networks=[job(1, True)], slow={"network ls"})
    fake = Fake()
    assert networks_round(fake, tasks_db, docker) == ""
    assert docker.removed() == [] and "DOCKER GUARD could not list networks: no answer in 30 s" in fake.logs


def test_nothing_runs_while_docker_is_slow_dead_or_paused(tasks_db):
    docker = FakeDocker(containers=[job(1)], networks=[job(1, True)] * 30)
    fake = Fake()
    networks_round(fake, tasks_db, docker, state="slow")
    networks_round(fake, tasks_db, docker, state="dead")
    dg.save({"paused_by": "plan", "since": NOW, "runners": ["DILSHAN-2"]})
    networks_round(fake, tasks_db, docker)
    dg.save({"paused_by": "guard", "since": NOW, "runners": ["DILSHAN-2"]})
    networks_round(fake, tasks_db, docker, state="slow")
    assert docker.calls == [] and not fake.pushed


def test_over_25_networks_pushes_once_every_2_hours_and_logs_back_to_normal(tasks_db):
    docker = FakeDocker(networks=[job(2, True)] * 25)  # a running task: nothing to remove
    fake = Fake()
    networks_round(fake, tasks_db, docker)
    assert not fake.pushed and not dg.NET_STATE.exists()
    docker.networks.append(job(2, True))
    networks_round(fake, tasks_db, docker)
    assert len(fake.pushed) == 1 and fake.pushed[0].startswith("26 Gitea job networks")
    assert "No leftovers of ended jobs to remove." in fake.pushed[0]
    networks_round(fake, tasks_db, docker, now=NOW + dg.NET_REPEAT - 1)
    assert len(fake.pushed) == 1
    networks_round(fake, tasks_db, docker, now=NOW + dg.NET_REPEAT)
    assert len(fake.pushed) == 2
    docker.networks.pop()
    networks_round(fake, tasks_db, docker, now=NOW + dg.NET_REPEAT + 600)
    networks_round(fake, tasks_db, docker, now=NOW + dg.NET_REPEAT + 1200)
    assert [m for m in fake.logs if "back to normal" in m] == ["DOCKER GUARD job networks back to normal: 25"]
    docker.networks.append(job(2, True))
    networks_round(fake, tasks_db, docker, now=NOW + dg.NET_REPEAT + 1800)
    assert len(fake.pushed) == 3  # high again after normal: a new alarm


def test_the_push_says_what_was_cleaned(tasks_db):
    docker = FakeDocker(containers=[job(1)], networks=[job(1, True)] + [job(2, True)] * 26)
    fake = Fake()
    networks_round(fake, tasks_db, docker)
    assert len(fake.pushed) == 1 and fake.pushed[0].startswith("27 Gitea job networks")
    assert "Removed 1 leftover container(s) and 1 network(s) of ended jobs, 26 networks left." in fake.pushed[0]


def test_an_unreadable_gitea_db_removes_nothing_but_still_alarms(tasks_db, tmp_path):
    docker = FakeDocker(containers=[job(1)], networks=[job(1, True)] * 26)
    fake = Fake()
    networks_round(fake, f"file:{tmp_path / 'missing.db'}?mode=ro", docker)
    assert docker.removed() == [] and len(fake.pushed) == 1
    assert any(m.startswith("DOCKER GUARD leftover cleanup skipped: OperationalError") for m in fake.logs)


@pytest.mark.parametrize("outcome, message, slow", [
    (dg.subprocess.TimeoutExpired("docker", 30), "no answer in 30 s", True),
    (FileNotFoundError(), "FileNotFoundError", False),
    (dg.subprocess.CompletedProcess([], 1, "", "Error: network has active endpoints\n"),
     "exit 1: Error: network has active endpoints", False),
])
def test_docker_reports_timeouts_and_failures_as_docker_error(monkeypatch, outcome, message, slow):
    def fake_run(cmd, **kw):
        assert kw["timeout"] == 30 and kw["creationflags"] == dg.NO_WINDOW
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    monkeypatch.setattr(dg.subprocess, "run", fake_run)
    with pytest.raises(dg.DockerError) as err:
        dg.docker(["network", "rm", "x"])
    assert str(err.value) == message and err.value.slow is slow

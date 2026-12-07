"""Round budget (#1653): slow git work can't push a Delivery Lead round past the 10-minute red."""

import importlib.util
import json
import pathlib
import subprocess
import sys
import types

import pytest

SCRIPTS = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
START = 1_800_000_000.0


class Clock:
    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now


def pr(n, mergeable=False, labels=("ready-to-merge",)):
    return {"number": n, "title": f"PR {n}", "mergeable": mergeable, "base": {"ref": "main"},
            "head": {"sha": f"{n:07d}abc", "ref": f"b{n}"}, "created_at": f"2026-11-14T0{n % 10}:00:00Z",
            "labels": [{"name": x} for x in labels]}


def sent_back(n):  # a fresh rounds candidate (#1659): sent back, an office/ branch, head unchanged for a day
    p = pr(n, mergeable=True, labels=("changes-requested",))
    p["head"]["ref"] = f"office/issue-{n}"
    return p


OPTIONAL = ["merge audit", "model guard", "usage pacer", "runner guard", "stuck alert", "auto bug tickets",
            "promise guard", "claude app guard", "idle guard", "starve guard", "ci retry", "nightly guard",
            "queue skip guard", "milestone guard", "clash report",
            "clash count"]  # after the merge step; wait past GUARD_BUDGET
ALARMS = ["runner guard", "stuck alert", "promise guard",
          "claude app guard"]  # #2187, #1539: of those, the ones that wait only past ALERT_BUDGET


@pytest.fixture
def office(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "import_bundles", types.SimpleNamespace(AUTH="", call=None))
    spec = importlib.util.spec_from_file_location("delivery_lead", SCRIPTS / "delivery_lead.py")
    dl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dl)
    run = types.SimpleNamespace(dl=dl, clock=Clock(), logs=[], git=[], prs=[], slow={}, gitea=[], guard_seconds=0,
                                ran=[], call_seconds=0, call_at=[])

    def git(*args, **kwargs):  # every git call is recorded; a slow one moves the fake clock
        run.git.append(args)
        run.clock.now += run.slow.get(args[0], run.slow.get("*", 1))
        if args[0] == "log":  # fresh rounds reads when a sent-back head was made (it uses the real time): long ago
            return 0, "1000"
        if "commit-tree" in args:
            return 0, "f" * 40
        return (1 if args[0] == "merge-tree" and args[-1].startswith("0000001") else 0), ""

    def call(method, path, body=None):
        run.gitea.append((method, path))
        if run.call_seconds:  # Gitea turned slow: each call runs to its timeout
            run.call_at.append(run.clock.now - START)
            run.clock.now += run.call_seconds
        if path.startswith("/labels"):
            return [{"name": "ready-to-merge", "id": 7}, {"name": "merge-conflict", "id": 8}]
        return [] if "/files" in path else None

    monkeypatch.setattr(dl, "HERE", tmp_path)
    monkeypatch.setattr(dl, "STATE", tmp_path / "delivery_lead_state.json")
    monkeypatch.setattr(dl, "LOG", tmp_path / "log.txt")
    monkeypatch.setattr(dl, "log", run.logs.append)
    run.real_push = dl.push
    monkeypatch.setattr(dl, "push", lambda title, msg: None)
    monkeypatch.setattr(dl, "open_prs", lambda: run.prs)
    monkeypatch.setattr(dl, "ensure_clone", lambda: git("fetch"))
    monkeypatch.setattr(dl, "DISK_GUARD", tmp_path / "none.py")
    monkeypatch.setattr(dl, "git", git)
    monkeypatch.setattr(dl, "call", call)
    monkeypatch.setattr(dl.tempfile, "mkdtemp", lambda prefix: str(tmp_path / prefix))

    def guard(name):  # a guard that is recorded when it runs and takes run.guard_seconds on the fake clock
        def step(*args, **kwargs):
            run.ran.append(name)
            run.clock.now += run.guard_seconds
        return types.SimpleNamespace(check=step, run=step, beat=step, write=step)

    monkeypatch.setattr(dl, "audit_merged", guard("merge_audit").check)
    for name in ("heartbeat", "wal_guard", "docker_guard", "speed_guard", "burn_guard", "model_guard", "runner_guard",
                 "stuck_alert", "auto_bug_tickets", "promise_guard", "claude_app_guard", "idle_guard", "starve_guard",
                 "ci_retry", "digest_guard", "red_tickets", "milestone_guard", "guard_status", "clash_week",
                 "clash_days", "usage_pacer_step"):
        monkeypatch.setitem(sys.modules, name, guard(name))
    # #1689: the real fresh rounds step, with Gitea's database and API faked: the office is on, nothing is busy
    spec = importlib.util.spec_from_file_location("fresh_rounds", SCRIPTS / "fresh_rounds.py")
    fr = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fr)
    monkeypatch.setattr(fr, "read_slots", lambda now, capacity, db_path: (0, 4, 0, 4))
    monkeypatch.setattr(fr, "runner_capacity", lambda: {"DILSHAN-2": 4})
    monkeypatch.setattr(fr, "paused", lambda call, now: "")
    monkeypatch.setattr(fr, "revise_busy", lambda call, p, now: "")
    monkeypatch.setitem(sys.modules, "fresh_rounds", fr)
    run.state = lambda: json.loads((tmp_path / "delivery_lead_state.json").read_text(encoding="utf-8"))
    return run


def budget_lines(run):
    return [line for line in run.logs if "skipped: round budget" in line]


def round_line(run):
    return next(line for line in run.logs if "round took" in line)


def test_a_normal_fast_round_skips_nothing(office):
    # 1 has a real conflict, 2 git can merge alone, 3 is clean, 5 is sent back and waits for a fresh round
    office.prs = [pr(1), pr(2), pr(3, mergeable=True), sent_back(5)]
    office.dl.main(clock=office.clock)
    assert budget_lines(office) == []
    assert ("push", "origin", "HEAD:refs/heads/b2") in office.git  # catch-up ran
    assert ("DELETE", "/issues/1/labels/7") in office.gitea  # the conflict guard ran
    assert ("push", "origin", f"{'f' * 40}:refs/heads/office/issue-5") in office.git  # fresh rounds ran
    assert set(office.state()["caught_up"]) == {"1", "2"}
    assert office.state()["fresh_rounds"]["now"]["started"] == 1
    assert {"merge_audit", "burn_guard", "model_guard", "runner_guard", "auto_bug_tickets", "promise_guard",
            "claude_app_guard", "idle_guard", "starve_guard", "ci_retry", "digest_guard", "red_tickets",
            "milestone_guard"} <= set(office.ran)
    assert office.state()["round_seconds"] < 60


def test_a_slow_fetch_skips_the_rest_of_the_git_work_and_the_round_stays_under_ten_minutes(office):
    office.prs = [pr(1), pr(2), pr(3, mergeable=True)]
    office.slow["fetch"] = 9 * 60  # the conflict guard's fetch hangs for 9 minutes
    office.dl.main(clock=office.clock)
    assert "burn_guard" in office.ran  # before the fetch
    assert budget_lines(office) == ["conflict guard skipped: round budget", "catch-up skipped: round budget",
                                    "fresh rounds skipped: round budget"] + [f"{g} skipped: round budget"
                                                                             for g in OPTIONAL]  # past GUARD_BUDGET
    assert [a[0] for a in office.git] == ["fetch"]  # no merge-tree, worktree, merge or push after it
    assert ("DELETE", "/issues/1/labels/7") not in office.gitea
    state = office.state()
    assert state["caught_up"] == {}  # carried over: the next round catches 1 and 2 up
    assert state["round_seconds"] < 600
    assert any("handed #1 to the merge helper" in line for line in office.logs)  # the merge step still ran
    assert any("conflict guard 540s" in line and "round took" in line for line in office.logs)


def test_git_calls_at_their_timeout_just_under_the_budget_still_end_the_round_before_the_red(office, monkeypatch):
    office.prs = [pr(2), pr(4)]  # both clash, git can merge both alone
    office.slow["*"] = office.dl.GIT_TIMEOUT  # Gitea is slow: every git call runs to its timeout
    office.dl.DISK_GUARD.write_text("", encoding="utf-8")

    def slow_disk_guard(*args, **kwargs):  # puts catch-up's first budget check 1 s under the budget
        office.clock.now += office.dl.ROUND_BUDGET - 1 - 3 * office.dl.GIT_TIMEOUT  # after fetch + 2 merge-trees

    monkeypatch.setattr(office.dl.subprocess, "run", slow_disk_guard)
    office.dl.main(clock=office.clock)
    # checked again before the push; fresh rounds then starts no git work. #2187: the slow git work also takes the
    # round past GUARD_BUDGET (4 minutes now), so the optional guards wait for the next round too; the alarms still run
    lines = budget_lines(office)
    assert lines[:2] == ["catch-up skipped: round budget", "fresh rounds skipped: round budget"]
    assert lines[2:] == [f"{g} skipped: round budget" for g in OPTIONAL if g not in ALARMS]
    assert {"runner_guard", "promise_guard", "claude_app_guard", "digest_guard", "red_tickets"} <= set(office.ran)
    assert not [a for a in office.git if a[0] == "push"]
    assert ("worktree", "remove", "--force", str(office.dl.tempfile.mkdtemp(prefix="dl-2-"))) in office.git
    state = office.state()
    assert state["caught_up"] == {}  # neither 2 nor 4 is held back for 2 hours
    assert state["round_seconds"] < 600


def test_slow_guards_before_the_git_work_skip_it_whole(office, monkeypatch):
    office.prs = [pr(1), pr(2)]
    office.dl.DISK_GUARD.write_text("", encoding="utf-8")

    def slow_disk_guard(*args, **kwargs):  # a read-only guard that takes 8 minutes on a busy disk
        office.clock.now += 8 * 60

    monkeypatch.setattr(office.dl.subprocess, "run", slow_disk_guard)
    office.dl.main(clock=office.clock)
    git_work = ["burn guard", "loop breaker", "conflict guard", "catch-up", "fresh rounds"]
    assert budget_lines(office) == [f"{g} skipped: round budget" for g in git_work + OPTIONAL]
    assert office.git == []
    assert office.state()["round_seconds"] < 600


def test_a_round_where_every_step_is_slow_ends_before_the_red_and_saves_its_state(office):
    """#1689, the whole-round check: #1653 budgeted two steps, and the fresh rounds step added after it was not."""
    office.prs = [pr(1), pr(2), pr(4)] + [sent_back(n) for n in range(10, 15)]
    office.slow["*"] = office.dl.GIT_TIMEOUT  # every git call runs to its timeout
    office.guard_seconds = 40  # and every guard is slow too
    office.dl.main(clock=office.clock)
    state = office.state()
    assert state["round_seconds"] < 600
    assert any("round took" in line for line in office.logs)
    assert office.ran[-4:] == ["digest_guard", "red_tickets", "heartbeat", "guard_status"]  # always run
    assert "milestone guard skipped: round budget" in office.logs


def test_a_guard_starting_just_under_the_guard_budget_starts_no_gitea_call_past_it(office, monkeypatch):
    """#1689 review: auto bug tickets starting at 7:59 with three 60 s label-page reads ended at 10:59, and the digest
    and red tickets then made their own calls. #2187: the digest keeps the later ALERT_BUDGET line, so its call at
    GUARD_BUDGET + 59 s still goes out."""
    def reach_the_line(*args, **kwargs):  # the round reaches auto bug tickets 1 s under the line; Gitea turns slow
        office.clock.now = START + office.dl.GUARD_BUDGET - 1
        office.call_seconds = 60

    def label_pages(gitea, log):
        for page in (1, 2, 3):
            gitea("GET", f"/labels?limit=50&page={page}")

    def digest(gitea, *args, **kwargs):
        office.ran.append("digest_guard")
        gitea("GET", "/issues?state=open&type=issues&labels=office-queue&limit=50&page=1")

    monkeypatch.setitem(sys.modules, "runner_guard", types.SimpleNamespace(check=reach_the_line))
    monkeypatch.setitem(sys.modules, "auto_bug_tickets", types.SimpleNamespace(run=label_pages))
    monkeypatch.setitem(sys.modules, "digest_guard", types.SimpleNamespace(check=digest))
    office.dl.main(clock=office.clock)
    # auto bug tickets: only the call already started before the line; then the digest's, under ALERT_BUDGET
    assert office.call_at == [office.dl.GUARD_BUDGET - 1, office.dl.GUARD_BUDGET - 1 + 60]
    assert "auto bug tickets skipped: round budget" in office.logs
    assert "digest_guard" in office.ran and "heartbeat" in office.ran
    assert office.state()["round_seconds"] == office.dl.GUARD_BUDGET - 1 + 2 * 60 <= 9 * 60


def test_the_burn_guard_still_runs_when_the_merge_step_is_slow(office, monkeypatch):
    """#1689 review: the merge step has no budget; a slow Gitea must not skip the burn guard round after round."""
    office.prs = [pr(3, mergeable=True)]

    def slow_merge_step(*args, **kwargs):
        office.clock.now += 9 * 60
        return "nothing to hand over"

    monkeypatch.setattr(office.dl, "merge_step", slow_merge_step)
    office.dl.main(clock=office.clock)
    assert "burn_guard" in office.ran
    assert "burn guard skipped: round budget" not in office.logs
    assert "merge audit skipped: round budget" in office.logs  # the guards after the merge step wait


def ci_round(office, monkeypatch, read):
    """#2137 review: the real CI retry in a whole round, with 15 open PRs whose `CI /` job failed. `read` is its log
    read, which is not a budgeted Gitea call."""
    spec = importlib.util.spec_from_file_location("ci_retry", SCRIPTS / "ci_retry.py")
    ci = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ci)
    monkeypatch.setitem(sys.modules, "ci_retry",
                        types.SimpleNamespace(check=lambda *args, **kwargs: ci.check(*args, read=read, **kwargs)))
    fake = office.dl.call

    def call(method, path, body=None):
        if path.startswith("/pulls?state=open"):
            return [{"number": n, "head": {"sha": f"s{n}"}} for n in range(1, 16)]
        if path.startswith("/commits/s"):
            n = int(path.split("/")[2][1:])
            return {"statuses": [{"context": "CI / test (3.12)", "status": "failure",
                                  "target_url": f"/x/actions/runs/{n}/jobs/{100 + n}"}]}
        return fake(method, path, body)

    monkeypatch.setattr(office.dl, "call", call)


def test_slow_ci_log_reads_stop_at_the_guard_budget_and_each_job_is_read_once(office, monkeypatch):
    reads = []

    def slow(job):  # every log read runs to its 30 s timeout, and the tests really failed
        reads.append(job)
        office.clock.now += 30
        return "FAILED tests/test_a.py\n##[error]Process completed with exit code 1."

    ci_round(office, monkeypatch, slow)
    office.dl.main(clock=office.clock)
    assert reads == [101, 102]  # #2187: the 60 s guard budget ends the step after two 30 s reads (READS is 3)
    assert "ci retry stopped after its 60 s budget; the rest waits for the next round" in office.logs
    assert office.state()["round_seconds"] < 3 * 60
    office.dl.main(clock=office.clock)
    assert reads == [101, 102, 103, 104]  # the next two: none is read again
    assert not [path for _, path in office.gitea if "rerun" in path]


def test_a_ci_log_read_that_hangs_costs_one_read_and_is_not_read_again(office, monkeypatch):
    reads = []

    def hang(job):
        reads.append(job)
        office.clock.now += 30
        raise TimeoutError("timed out")

    ci_round(office, monkeypatch, hang)
    office.dl.main(clock=office.clock)
    assert reads == [101] and "ci retry skipped: TimeoutError" in office.logs
    assert "digest_guard" in office.ran and office.state()["round_seconds"] < 2 * 60
    office.dl.main(clock=office.clock)
    assert reads == [101, 102]


def test_no_ci_log_read_starts_past_the_round_budget(office, monkeypatch):
    reads = []
    ci_round(office, monkeypatch, lambda job: reads.append(job) or "")

    def late(*args, **kwargs):  # the round reaches the CI retry past ROUND_BUDGET
        office.clock.now = START + office.dl.ROUND_BUDGET

    monkeypatch.setitem(sys.modules, "claude_app_guard", types.SimpleNamespace(check=late))
    office.dl.main(clock=office.clock)
    assert reads == [] and office.state()["ci_retry_read"] == []  # the next round reads them


def test_fresh_rounds_past_the_budget_starts_no_git_work_and_keeps_its_slot_reading(office, monkeypatch):
    office.prs = [sent_back(n) for n in range(10, 13)]
    office.dl.DISK_GUARD.write_text("", encoding="utf-8")

    def slow_disk_guard(*args, **kwargs):  # the round is past ROUND_BUDGET before the fresh rounds step
        office.clock.now += office.dl.ROUND_BUDGET

    monkeypatch.setattr(office.dl.subprocess, "run", slow_disk_guard)
    office.dl.main(clock=office.clock)
    assert "fresh rounds skipped: round budget" in office.logs
    assert office.git == []  # no git log, commit or push
    reading = office.state()["fresh_rounds"]["now"]
    assert (reading["free"], reading["waiting"], reading["open"]) == (4, 0, 3)
    assert reading["paused"] == "round budget"  # not "slots idle": nothing was tried
    assert "burn guard skipped: round budget" not in office.logs  # still under GUARD_BUDGET: the guards ran


class Hung:
    """#2080: every process the round starts never answers. Without a timeout it holds the round on the fake clock
    until the 15-minute stop; with one it takes that long and times out, and the kill ends it."""

    def __init__(self, office):
        self.office, self.cmds, self.killed = office, [], []

    def wait(self, cmd, timeout):
        if timeout is None:
            self.office.clock.now += self.office.dl.ROUND_LIMIT
        else:
            self.office.clock.now += timeout
            raise subprocess.TimeoutExpired(cmd, timeout)

    def run(self, cmd, timeout=None, **kwargs):  # subprocess.run
        self.cmds.append(cmd)
        self.wait(cmd, timeout)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    def popen(self, cmd, **kwargs):  # subprocess.Popen
        self.cmds.append(cmd)
        proc = types.SimpleNamespace(pid=4242, returncode=0)

        def communicate(timeout=None):
            if proc not in self.killed:
                self.wait(cmd, timeout)
            return b"", b""

        def wait(timeout=None):  # push waits on the process itself (#2080)
            communicate(timeout)
            return 0

        proc.communicate, proc.wait = communicate, wait
        proc.kill = lambda: self.killed.append(proc)
        return proc


@pytest.fixture
def hung(office, monkeypatch):
    fake = Hung(office)
    monkeypatch.setattr(office.dl.subprocess, "run", fake.run)
    monkeypatch.setattr(office.dl.subprocess, "Popen", fake.popen)
    monkeypatch.setattr(office.dl, "WINDOWS", False)
    monkeypatch.setattr(office.dl, "push", office.real_push)  # the real push, starting notify.py
    return fake


def test_a_push_that_never_returns_costs_one_step_not_the_round(office, hung, monkeypatch):
    """#2080: the 26 Nov round ran into the 15-minute stop. Budgets stop new calls, not a call that never returns."""
    def docker_down(call, push, log):  # a guard before any budget that pushes
        push("ARVEX office paused", "Docker isn't working on DILSHAN.")

    monkeypatch.setitem(sys.modules, "docker_guard", types.SimpleNamespace(check=docker_down))
    office.prs = [pr(3, mergeable=True)]
    office.dl.main(clock=office.clock)
    state = office.state()  # saved
    assert state["round_seconds"] < 600
    assert "push timed out after 30s: ARVEX office paused" in office.logs
    assert any("round took" in line and "docker guard 30s" in line for line in office.logs)  # names the step
    assert len(hung.killed) == 1  # notify.py was killed, not left holding the round
    assert budget_lines(office) == []  # one hung push costs 30 s, and the rest of the round still runs
    assert "handed #3 to the merge helper" in round_line(office)


def test_a_guard_before_the_merge_step_whose_calls_hang_still_ends_the_round_in_time(office, hung, monkeypatch):
    """#2080, second case: the real Docker guard and the disk guard script with every process they start hanging."""
    monkeypatch.setattr(sys.modules["digest_guard"], "free_gb", lambda: 100.0, raising=False)  # its disk reading
    spec = importlib.util.spec_from_file_location("docker_guard", SCRIPTS / "docker_guard.py")
    dg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dg)
    monkeypatch.setattr(dg, "STATE", office.dl.HERE / "docker_guard_state.json")
    monkeypatch.setattr(dg, "NET_STATE", office.dl.HERE / "docker_networks_state.json")
    monkeypatch.setitem(sys.modules, "docker_guard", dg)
    office.dl.DISK_GUARD.write_text("", encoding="utf-8")
    office.prs = [pr(3, mergeable=True)]
    office.dl.main(clock=office.clock)
    assert ["docker", "info", "--format", "{{.ServerVersion}}"] in hung.cmds  # the real probe ran, and hung
    state = office.state()
    assert state["round_seconds"] < 600
    line = round_line(office)
    assert "docker guard 30s" in line and "disk guard 30s" in line
    assert "disk guard skipped: TimeoutExpired" in office.logs
    assert budget_lines(office) == []


def test_a_hung_notify_costs_one_push_timeout_a_round_however_many_guards_push(office, hung, monkeypatch):
    """#2080 review: notify.py hangs on every push and the promise guard starts just under GUARD_BUDGET with 4 missed
    promises. At 30 s a push, its 4 pushes and the digest's would end the round past the 10-minute red."""
    def long_guards(*args, **kwargs):  # the guards before it ran long; from here Gitea answers only at its timeout
        office.clock.now = START + office.dl.GUARD_BUDGET - 1
        office.call_seconds = 60

    def promises(gitea, push, log, state):  # promise_guard: one comments read, then up to 3 pushes and a summary
        gitea("GET", "/issues/1/comments")
        for n in range(4):
            push("ARVEX promise missed", f"Ticket {n}")

    def digest(gitea, push, log, state, prs, last_round_seconds=None):
        push("ARVEX digest", "1 thing stuck")

    monkeypatch.setitem(sys.modules, "model_guard", types.SimpleNamespace(check=long_guards))
    monkeypatch.setitem(sys.modules, "promise_guard", types.SimpleNamespace(check=promises))
    monkeypatch.setitem(sys.modules, "digest_guard", types.SimpleNamespace(check=digest))
    office.prs = [pr(3, mergeable=True)]
    office.dl.main(clock=office.clock)
    assert office.state()["round_seconds"] <= 9 * 60  # the worst case in lead_round.py, under the 10-minute red
    assert sum("--high" in cmd for cmd in hung.cmds) == 1 and len(hung.killed) == 1  # notify.py started once
    assert "push timed out after 30s: ARVEX promise missed" in office.logs
    skipped = [line for line in office.logs if line.startswith("push skipped, notify.py hung earlier this round: ")]
    assert len(skipped) == 4 and skipped[-1].endswith(": ARVEX digest")


def test_the_next_round_pushes_again_after_a_push_hung(office, hung, monkeypatch):
    def docker_down(call, push, log):
        push("ARVEX office paused", "Docker isn't working on DILSHAN.")
        push("ARVEX office paused", "Still down.")

    monkeypatch.setitem(sys.modules, "docker_guard", types.SimpleNamespace(check=docker_down))
    office.dl.main(clock=office.clock)
    office.dl.main(clock=office.clock)
    assert sum("--high" in cmd for cmd in hung.cmds) == 2  # one try each round; each round's second push skipped


class FakeTimer:
    """threading.Timer that only fires when the test says so."""
    made = []

    def __init__(self, seconds, fn):
        self.seconds, self.fn, self.daemon = seconds, fn, False
        FakeTimer.made.append(self)

    def start(self):
        pass


@pytest.mark.parametrize("where, named", [
    ("speed_guard", "speed guard"),  # a guard before the merge step, with no budget
    ("merge_step", "merge step"),
    ("runner_guard", "runner guard"),  # a budgeted guard after the merge step
    ("red_tickets", "red tickets"),
])
def test_the_15_minute_stop_names_the_step_that_was_running(office, monkeypatch, where, named):
    """#2080: a stopped round never writes its "round took" line, so the stop itself says where it was stuck."""
    FakeTimer.made = []
    monkeypatch.setattr(office.dl.lead_round.threading, "Timer", FakeTimer)

    def exit_(code):
        raise SystemExit(code)

    monkeypatch.setattr(office.dl.os, "_exit", exit_)

    def stuck(*args, **kwargs):  # the call never returns, so the timer fires while it runs
        FakeTimer.made[0].fn()

    if where == "merge_step":
        monkeypatch.setattr(office.dl, "merge_step", stuck)
    else:
        monkeypatch.setitem(sys.modules, where, types.SimpleNamespace(check=stuck))
    with pytest.raises(SystemExit):
        office.dl.main(clock=office.clock)
    assert FakeTimer.made[0].seconds == office.dl.ROUND_LIMIT
    assert office.logs[-1] == f"ROUND STOPPED after 15 minutes: it was stuck in {named}"
    assert office.state()["round_seconds"] == office.dl.ROUND_LIMIT


def test_a_push_timeout_on_windows_kills_the_whole_notify_tree(bare, monkeypatch):
    dl, logs = bare
    popen = FakePopen(hang=("--high",))
    ran = []
    monkeypatch.setattr(dl.subprocess, "Popen", popen)
    monkeypatch.setattr(dl.subprocess, "run", lambda cmd, **kwargs: ran.append(cmd))
    monkeypatch.setattr(dl, "WINDOWS", True)
    assert dl.push("ARVEX merge stuck", "PR 7 waited") is False
    assert ran == [["taskkill", "/F", "/T", "/PID", "4242"]]  # a `python` launcher's child goes too
    assert len(popen.killed) == 1
    assert logs == ["push timed out after 30s: ARVEX merge stuck"]  # the title only, never the message


def test_a_push_gives_notify_no_pipe_so_a_child_holding_one_cant_make_a_sent_push_look_hung(bare, monkeypatch):
    """#2080 review: with a pipe, notify.py could send and exit while a child still held its output, and the push then
    timed out as not sent, so the battery guard sent the same alert again next round. Its output was never read."""
    dl, logs = bare
    started = []

    def popen(cmd, **kwargs):
        started.append(kwargs)
        return types.SimpleNamespace(wait=lambda timeout: 0)  # exited: nothing else to wait for

    monkeypatch.setattr(dl.subprocess, "Popen", popen)
    assert dl.push("ARVEX battery low", "Plug in the laptop.") is True
    assert started[0]["stdout"] == subprocess.DEVNULL and started[0]["stderr"] == subprocess.DEVNULL
    assert logs == []


AUTH = "Authorization: Basic YXJ2ZXgtYm90OmZha2UtdG9rZW4tZm9yLXRlc3RzLW9ubHk="  # a fake, not the real token


class FakePopen:
    """git as a process: a command holding a word from `hang` never answers, so communicate() times out until killed."""

    def __init__(self, hang=()):
        self.hang, self.calls, self.killed = hang, [], []

    def __call__(self, cmd, **kwargs):
        self.calls.append(cmd)
        proc = types.SimpleNamespace(pid=4242, returncode=0)
        hangs = any(h in cmd for h in self.hang)

        def communicate(timeout=None):
            if hangs and proc not in self.killed:
                assert timeout is not None, "a hung git call with no timeout blocks the round"
                raise subprocess.TimeoutExpired(cmd, timeout)
            return "", ""

        def wait(timeout=None):  # push waits on the process itself (#2080)
            communicate(timeout)
            return 0

        proc.communicate, proc.wait = communicate, wait
        proc.kill = lambda: self.killed.append(proc)
        return proc


@pytest.fixture
def bare(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "import_bundles", types.SimpleNamespace(AUTH=AUTH, call=None))
    spec = importlib.util.spec_from_file_location("delivery_lead", SCRIPTS / "delivery_lead.py")
    dl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dl)
    monkeypatch.setattr(dl.tempfile, "mkdtemp", lambda prefix: str(tmp_path / prefix))
    monkeypatch.setattr(dl, "WINDOWS", False)
    logs = []
    monkeypatch.setattr(dl, "log", logs.append)
    return dl, logs


def test_every_git_call_has_a_timeout_and_a_timed_out_catch_up_removes_its_worktree(bare, monkeypatch):
    dl, _ = bare
    popen = FakePopen(hang=("--no-edit",))  # the catch-up merge hangs
    monkeypatch.setattr(dl.subprocess, "Popen", popen)
    with pytest.raises(RuntimeError, match="^git merge timed out after 60s$"):
        dl.catch_up_clean([pr(2)], {"caught_up": {}})
    assert "worktree" in popen.calls[-1] and "remove" in popen.calls[-1]  # still removed after the timeout
    for cmd in popen.calls:  # a stalled http transfer also ends itself
        assert "http.lowSpeedLimit=1000" in cmd and "http.lowSpeedTime=30" in cmd


def test_a_timed_out_git_call_logs_no_part_of_the_token(bare, monkeypatch):
    dl, _ = bare
    monkeypatch.setattr(dl.subprocess, "Popen", FakePopen(hang=("fetch",)))
    with pytest.raises(RuntimeError) as err:
        dl.git("fetch", "-q", "origin")
    logged = f"conflict guard skipped: {type(err.value).__name__}: {str(err.value)[:120]}"  # as main() logs it
    assert logged == "conflict guard skipped: RuntimeError: git fetch timed out after 60s"
    assert err.value.__suppress_context__  # no TimeoutExpired, with the command line, in a traceback either
    assert AUTH.split()[-1][:8] not in logged


def test_a_timed_out_worktree_cleanup_does_not_hide_the_merge_error(bare, monkeypatch):
    dl, logs = bare
    monkeypatch.setattr(dl.subprocess, "Popen", FakePopen(hang=("--no-edit", "remove")))
    with pytest.raises(RuntimeError, match="^git merge timed out"):
        dl.catch_up_clean([pr(2)], {"caught_up": {}})
    assert logs == ["#2 catch-up worktree not removed: git worktree timed out after 60s"]


def test_a_timeout_on_windows_kills_the_whole_git_tree(bare, monkeypatch):
    dl, _ = bare
    popen = FakePopen(hang=("push",))
    ran = []
    monkeypatch.setattr(dl.subprocess, "Popen", popen)
    monkeypatch.setattr(dl.subprocess, "run", lambda cmd, **kwargs: ran.append(cmd))
    monkeypatch.setattr(dl, "WINDOWS", True)
    with pytest.raises(RuntimeError, match="^git push timed out"):
        dl.git("push", "origin", "HEAD:refs/heads/b2")
    assert ran == [["taskkill", "/F", "/T", "/PID", "4242"]]  # git-remote-http.exe goes too, not only git.exe
    assert len(popen.killed) == 1


def test_a_stuck_taskkill_still_kills_git_and_raises_the_clean_timeout(bare, monkeypatch):
    dl, _ = bare
    popen = FakePopen(hang=("push",))

    def stuck_taskkill(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])

    monkeypatch.setattr(dl.subprocess, "Popen", popen)
    monkeypatch.setattr(dl.subprocess, "run", stuck_taskkill)
    monkeypatch.setattr(dl, "WINDOWS", True)
    with pytest.raises(RuntimeError, match="^git push timed out after 60s$"):
        dl.git("push", "origin", "HEAD:refs/heads/b2")
    assert len(popen.killed) == 1  # git.exe is still killed

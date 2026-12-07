"""Burn guard (#1458): pause only when Claude jobs keep failing and nothing merges. No network, no Gitea."""

import importlib.util
import pathlib
import sqlite3
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"))  # burn_guard imports job_failures
spec = importlib.util.spec_from_file_location(
    "burn_guard", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "burn_guard.py")
bg = importlib.util.module_from_spec(spec)
sys.modules["burn_guard"] = bg  # dataclasses look their module up while the class is built
spec.loader.exec_module(bg)


def test_the_6_7_nov_night_counts_as_burning():
    assert bg.Burn(jobs=60, failed=34, merged=0).burning


def test_merges_mean_no_burn():
    assert not bg.Burn(jobs=60, failed=34, merged=1).burning


def test_a_quiet_office_is_not_burning():
    assert not bg.Burn(jobs=7, failed=7, merged=0).burning


def test_mostly_passing_jobs_are_not_burning():
    assert not bg.Burn(jobs=20, failed=9, merged=0).burning


def test_check_pauses_once_and_pushes(monkeypatch):
    monkeypatch.setattr(bg, "measure", lambda now=None, db_path=None, state=None: bg.Burn(60, 40, 0))
    made, pushed = [], []

    def call(method, path, body=None):
        if path.startswith("/issues?"):
            return [{"number": 1}] if made else []
        if path.startswith("/labels"):
            return [{"name": "office-paused", "id": 69}] if "page=1" in path else []
        if method == "GET":  # #2275: the milestone lookup; none here, the ticket is filed without one
            return []
        made.append(body)
        return {"number": 2000}

    state = {}
    assert bg.check(call, lambda t, m: pushed.append(m), lambda m: None, state) == "paused #2000"
    assert made[0]["labels"] == [69] and len(pushed) == 1
    assert bg.check(call, lambda t, m: pushed.append(m), lambda m: None, state) == "already paused"
    assert len(pushed) == 1


def test_check_makes_the_label_on_a_new_gitea(monkeypatch):
    monkeypatch.setattr(bg, "measure", lambda now=None, db_path=None, state=None: bg.Burn(60, 40, 0))
    posts = []

    def call(method, path, body=None):
        if path.startswith("/issues?"):
            return [{"number": 5}]  # Gitea ignores an unknown label filter and lists any open issue
        if method == "GET":
            return []
        posts.append((path, body))
        return {"id": 77} if path == "/labels" else {"number": 2001}

    assert bg.check(call, lambda t, m: None, lambda m: None, {}) == "paused #2001"
    assert posts[0] == ("/labels", {"name": "office-paused", "color": "#b60205"})
    assert posts[1][1]["labels"] == [77]


NOW = 1_000_000
TIMEOUT_LOG = "2025/11/21 pushing artifact: Post http://gitea: context deadline exceeded\n"
OUT_OF_TURNS_LOG = "result: error_max_turns\nalso: context deadline exceeded\n"


def make_db(tmp_path, jobs, merged=1):
    """Gitea's own tables as the guard reads them: `updated` is set when a job stops, and has the index the guard
    reads by (#1526). Each job is (id, run_id, name, status, started, stopped, updated, log_filename)."""
    path = tmp_path / "gitea.db"
    db = sqlite3.connect(path)
    db.execute("create table action_run_job (id int, run_id int, name text, status int, started int, stopped int, "
               "updated int, log_filename text)")
    db.execute("create index IDX_action_run_job_updated on action_run_job (updated)")
    db.execute("create table pull_request (has_merged int, merged_unix int)")
    db.executemany("insert into action_run_job values (?,?,?,?,?,?,?,?)", jobs)
    if merged:
        db.execute("insert into pull_request values (1, ?)", (NOW - 60,))
    db.commit()
    db.close()
    return f"file:{path}?mode=ro"


def job(job_id, name="developer", status=2, stopped=NOW - 60, started=NOW - 400, log="", run_id=7):
    return (job_id, run_id, name, status, started, stopped, stopped, log)


def logs(mapping):
    return lambda name: mapping.get(name)


def test_measure_counts_only_role_jobs_in_the_window(tmp_path):
    db = make_db(tmp_path, [
        job(1),                                       # failed role job: counts
        job(2, "approver", 1),                        # passed role job: counts
        job(3, started=NOW - 62),                     # failed in 2 seconds (Docker down): ignored (#1542)
        job(4, "approver", started=0),                # never started: ignored (#1542)
        job(5, "test"),                               # not a Claude role: ignored
        job(6, "qa-tester", stopped=NOW - 3 * 3600),  # outside the window: ignored
        (7, 7, "fix", 6, NOW - 400, 0, NOW - 60, ""),  # still running: ignored
    ])
    assert bg.measure(NOW, db) == bg.Burn(jobs=2, failed=1, merged=1)


def test_measure_sorts_failures_into_real_timeout_and_cancelled(tmp_path):
    db = make_db(tmp_path, [
        job(1, log="t"),                              # Gitea timeout
        job(2, log="o"),                              # out of turns: real, even with a timeout line in the log
        job(3, log="n"),                              # no log found: real, as before
        job(4, "approver", 1),                        # passed
        (5, 7, "developer", 3, 0, 0, NOW - 30, ""),   # cancelled before it started (stopped=0)
        (6, 7, "test", 3, 0, 0, NOW - 30, ""),        # cancelled, but not a role job
    ])
    burn = bg.measure(NOW, db, read_tail=logs({"t": TIMEOUT_LOG, "o": OUT_OF_TURNS_LOG}))
    assert (burn.jobs, burn.failed, burn.timeouts, burn.cancelled) == (3, 2, 1, 1)
    assert burn.retry == [(7, 1, NOW - 60, 0)]
    assert burn.line() == ("last 2 h: 3 Claude role jobs, 2 real failures, 1 Gitea timeouts/refused, 0 Docker down, "
                           "1 cancelled, 1 PRs merged")


DOCKER_LOG = "step 3\nCannot connect to the Docker daemon at unix:///var/run/docker.sock.\n"


def test_jobs_that_failed_while_docker_was_down_neither_count_nor_re_run(tmp_path):
    """#1986: Docker went away under eight long role jobs; with no merge they must not pause the office."""
    db = make_db(tmp_path, [job(i, log="d") for i in range(8)] + [job(9, log="r")], merged=0)
    burn = bg.measure(NOW, db, read_tail=logs({"d": DOCKER_LOG, "r": "exit code 1"}))
    assert (burn.jobs, burn.failed, burn.docker, burn.timeouts, burn.retry) == (1, 1, 8, 0, [])
    assert not burn.burning and "8 Docker down" in burn.line()


def test_the_hot_fix_rule_stays_beside_the_pattern(tmp_path):
    """#1986 review: jobs that failed after 415-425 s (the 23 Nov outage) count as Docker down even with no log."""
    stalled = [job(i, stopped=NOW - 60, started=NOW - 60 - 420, log="n") for i in range(8)]
    db = make_db(tmp_path, stalled + [job(9, stopped=NOW - 60, started=NOW - 60 - 430, log="n")], merged=0)
    burn = bg.measure(NOW, db, read_tail=logs({}))
    assert (burn.jobs, burn.failed, burn.docker) == (1, 1, 8) and not burn.burning


def test_the_stall_rule_comes_before_the_log(tmp_path):
    """#1986 review: a 420 s job whose log reads like a Gitea timeout is still Docker down, and is never re-run."""
    db = make_db(tmp_path, [job(1, stopped=NOW - 60, started=NOW - 60 - 420, log="t")], merged=0)
    burn = bg.measure(NOW, db, read_tail=logs({"t": TIMEOUT_LOG}))
    assert (burn.docker, burn.timeouts, burn.retry) == (1, 0, [])


def test_ten_timeouts_with_no_merge_do_not_burn(tmp_path):
    db = make_db(tmp_path, [job(i, log="t") for i in range(10)], merged=0)
    burn = bg.measure(NOW, db, read_tail=logs({"t": TIMEOUT_LOG}))
    assert (burn.jobs, burn.failed, burn.timeouts) == (0, 0, 10) and not burn.burning


def test_real_failures_still_burn_with_no_merge(tmp_path):
    db = make_db(tmp_path, [job(i, log="o") for i in range(10)], merged=0)
    assert bg.measure(NOW, db, read_tail=logs({"o": OUT_OF_TURNS_LOG})).burning


def test_a_timeout_that_used_its_retries_counts_as_real(tmp_path):
    db = make_db(tmp_path, [job(1, log="t")], merged=0)
    state = {"timeout_retries": {"1": [3, NOW - 1000]}}
    burn = bg.measure(NOW, db, state, read_tail=logs({"t": TIMEOUT_LOG}))
    assert (burn.jobs, burn.failed, burn.timeouts, burn.retry) == (1, 1, 0, [])


def quiet_gitea(paused=False, fail_rerun=False):
    calls = []

    def call(method, path, body=None):
        calls.append((method, path))
        if path.startswith("/issues?"):
            return [{"number": 1}] if paused else []
        if path.startswith("/labels"):
            return [{"name": "office-paused", "id": 69}] if "page=1" in path else []
        if fail_rerun:
            raise TimeoutError("slow")
        return {}
    return call, calls


def timeout_burn(*retry):
    return bg.Burn(0, 0, 0, len(retry), 0, list(retry))


def test_a_timed_out_job_is_re_run_alone_after_its_backoff(monkeypatch):
    stopped = NOW - 130
    monkeypatch.setattr(bg, "measure", lambda now=None, db_path=None, state=None: timeout_burn((7, 1, stopped, 0)))
    call, calls = quiet_gitea()
    state, lines = {}, []
    assert bg.check(call, lambda t, m: None, lines.append, state, NOW) == "ok"
    assert ("POST", "/actions/runs/7/jobs/1/rerun") in calls and all("rerun-failed" not in c[1] for c in calls)
    assert state["timeout_retries"]["1"] == [1, NOW]
    assert any("1 Gitea timeouts/refused" in line for line in lines)  # the summary


def test_a_timed_out_job_waits_for_its_backoff(monkeypatch):
    monkeypatch.setattr(bg, "measure", lambda now=None, db_path=None, state=None:
                        timeout_burn((7, 1, NOW - 100, 0), (7, 2, NOW - 200, 1)))  # 2 min not yet, 4 min not yet
    call, calls = quiet_gitea()
    assert bg.check(call, lambda t, m: None, lambda m: None, {}, NOW) == "ok"
    assert [c for c in calls if c[0] == "POST"] == []


def test_no_re_run_while_the_office_is_paused(monkeypatch):
    monkeypatch.setattr(bg, "measure", lambda now=None, db_path=None, state=None:
                        timeout_burn((7, 1, NOW - 1000, 0)))
    call, calls = quiet_gitea(paused=True)
    state = {}
    assert bg.check(call, lambda t, m: None, lambda m: None, state, NOW) == "ok"
    assert [c for c in calls if c[0] == "POST"] == [] and "timeout_retries" not in state


def test_a_gitea_error_on_a_re_run_is_not_counted_and_stops_the_round(monkeypatch):
    monkeypatch.setattr(bg, "measure", lambda now=None, db_path=None, state=None:
                        timeout_burn((7, 1, NOW - 1000, 0), (8, 2, NOW - 1000, 0)))
    call, calls = quiet_gitea(fail_rerun=True)
    state, lines = {}, []
    assert bg.check(call, lambda t, m: None, lines.append, state, NOW) == "ok"
    assert [c for c in calls if c[0] == "POST"] == [("POST", "/actions/runs/7/jobs/1/rerun")]  # stopped at the first
    assert state["timeout_retries"] == {} and any("next round" in line for line in lines)


def test_a_refused_re_run_skips_that_job_and_the_round_goes_on():
    import urllib.error
    calls = []

    def call(method, path, body=None):
        calls.append(path)
        if "/jobs/1/" in path:
            raise urllib.error.HTTPError(path, 400, "sibling still running", None, None)
        return {}
    state, lines = {}, []
    n = bg.retry_timeouts(call, lines.append, timeout_burn((7, 1, NOW - 1000, 0), (8, 2, NOW - 1000, 0)), state, NOW)
    assert n == 1 and len(calls) == 2 and list(state["timeout_retries"]) == ["2"]
    assert any("refused" in line and "400" in line for line in lines)


def test_retries_are_forgotten_after_two_windows():
    state = {"timeout_retries": {"1": [2, NOW - 3 * bg.WINDOW], "2": [1, NOW - 10]}}
    bg.retry_timeouts(quiet_gitea()[0], lambda m: None, timeout_burn(), state, NOW)
    assert list(state["timeout_retries"]) == ["2"]

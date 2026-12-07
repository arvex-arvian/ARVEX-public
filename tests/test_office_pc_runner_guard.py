"""Runner guard (#1498, #1526): offline and broken runners and a stuck office, from a small copy of Gitea's tables."""

import importlib.util
import json
import pathlib
import sqlite3

import pytest

OFFICE_PC = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
spec = importlib.util.spec_from_file_location("runner_guard", OFFICE_PC / "runner_guard.py")
rg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rg)
gr_spec = importlib.util.spec_from_file_location("gentle_runner", OFFICE_PC / "gentle_runner.py")
gr = importlib.util.module_from_spec(gr_spec)
gr_spec.loader.exec_module(gr)

NOW = 1_000_000


@pytest.fixture(autouse=True)
def no_real_drain_marks(tmp_path, monkeypatch):
    """problems() reads gentle_runner's real state file by default: a live mark on DILSHAN must not change a test."""
    monkeypatch.setattr(rg, "MODE_STATE", tmp_path / "no_light_mode_state.json")


def make_db(tmp_path, runners, jobs, steps=()):
    """runners: (id, name, disabled, last_online). jobs: (runner_id, status, started, stopped[, created]); a job's
    created time is its start unless given (a waiting job has started=0). steps: (job number from 1, step status);
    each job has one task with the job's number."""
    path = tmp_path / "gitea.db"
    db = sqlite3.connect(path)
    db.execute("create table action_runner (id int, name text, is_disabled int, last_online int, deleted int)")
    db.execute("create table action_task (id integer primary key, job_id int, runner_id int, updated int)")
    db.execute("create index IDX_action_task_updated on action_task (updated)")
    db.execute("create table action_task_step (id integer primary key, task_id int, status int)")
    db.execute("create table action_run_job "
               "(id integer primary key, status int, started int, stopped int, created int, updated int)")
    db.execute("create index IDX_action_run_job_updated on action_run_job (updated)")
    db.execute("create index IDX_action_run_job_status on action_run_job (status)")
    db.executemany("insert into action_runner values (?,?,?,?,0)", runners)
    for n, (runner, status, started, stopped, *created) in enumerate(jobs, 1):
        row = (n, status, started, stopped, created[0] if created else started, max(started, stopped))
        db.execute("insert into action_run_job values (?,?,?,?,?,?)", row)
        db.execute("insert into action_task values (?,?,?,?)", (n, n, runner, stopped))
    db.executemany("insert into action_task_step (task_id, status) values (?,?)", steps)
    db.commit()
    db.close()
    return f"file:{path}?mode=ro"


def keys(found):
    return sorted(k for k, _ in found)


def test_a_healthy_office_has_no_problems(tmp_path):
    db = make_db(tmp_path, [(1, "DILSHAN-2", 0, NOW - 30)], [(1, 1, NOW - 600, NOW - 300)])
    assert rg.problems(lambda m, p: [{"number": 1}], NOW, db) == []


def test_an_offline_runner_and_a_broken_runner_are_found(tmp_path):
    fast_fails = [(2, 2, NOW - 400 - i, NOW - 390 - i) for i in range(4)]  # 4 jobs failed in 10 seconds each
    old_fails = [(3, 2, NOW - 7200, NOW - 7190) for _ in range(9)]         # two hours ago: outside the window
    slow_fail = [(3, 2, NOW - 1200, NOW - 600)]                            # failed after 10 minutes: a real failure
    db = make_db(tmp_path, [(1, "DILSHAN-3", 0, NOW - 1200), (2, "PRIVATE", 0, NOW - 30), (3, "DILSHAN-2", 0, NOW - 30),
                            (4, "OLD", 1, NOW - 99999)], fast_fails + old_fails + slow_fail)
    found = rg.problems(lambda m, p: [{"number": 1}], NOW, db)
    assert keys(found) == ["broken:PRIVATE", "offline:DILSHAN-3"]


def test_no_open_prs_means_a_quiet_office_is_not_stuck(tmp_path):
    db = make_db(tmp_path, [(1, "DILSHAN-2", 0, NOW - 30)], [])
    assert rg.problems(lambda m, p: [], NOW, db) == []


OLD_JOBS = [(1, 1, NOW - 7200, NOW - 7100), (1, 2, NOW - 5000, NOW - 4900)]  # all ended over 30 minutes ago
WAITED = (1, 5, 0, 0, NOW - 2400)  # queued 40 minutes ago, no runner took it


def test_a_real_stall_is_stuck_when_a_job_waits_and_no_job_ended_in_the_window(tmp_path):
    db = make_db(tmp_path, [(1, "DILSHAN-2", 0, NOW - 30)], OLD_JOBS + [WAITED])
    found = rg.problems(lambda m, p: [{"number": 1}], NOW, db, paused=set())
    assert keys(found) == ["stuck"]
    assert "1 job" in found[0][1]


def test_a_job_running_for_over_30_minutes_with_none_ending_is_stuck(tmp_path):
    hung = (1, 6, NOW - 2400, 0)  # a runner took it 40 minutes ago and it never ended
    db = make_db(tmp_path, [(1, "DILSHAN-2", 0, NOW - 30)], OLD_JOBS + [hung])
    assert keys(rg.problems(lambda m, p: [{"number": 1}], NOW, db, paused=set())) == ["stuck"]


def test_a_quiet_office_with_open_prs_but_no_job_waiting_or_running_is_not_stuck(tmp_path):
    # #1859: overnight every open PR waited on a review, a person or the merge helper, and no job was queued
    blocked = (1, 7, 0, 0, NOW - 2400)  # waits for a job it `needs`: nothing a runner could pick up
    db = make_db(tmp_path, [(1, "DILSHAN-2", 0, NOW - 30)], OLD_JOBS + [blocked])
    assert rg.problems(lambda m, p: [{"number": 1}, {"number": 2}], NOW, db, paused=set()) == []


def test_a_job_queued_inside_the_window_after_a_quiet_spell_is_not_stuck_yet(tmp_path):
    # the first job of the morning was queued 5 minutes ago: it has not waited 30 minutes, so nothing is stuck
    fresh = [(1, 5, 0, 0, NOW - 300), (1, 6, NOW - 120, 0, NOW - 400)]
    db = make_db(tmp_path, [(1, "DILSHAN-2", 0, NOW - 30)], OLD_JOBS + fresh)
    assert rg.problems(lambda m, p: [{"number": 1}], NOW, db, paused=set()) == []


def test_a_job_that_ended_in_the_window_is_not_stuck_even_with_one_waiting(tmp_path):
    db = make_db(tmp_path, [(1, "DILSHAN-2", 0, NOW - 30)], [(1, 1, NOW - 900, NOW - 600), WAITED])
    assert rg.problems(lambda m, p: [{"number": 1}], NOW, db, paused=set()) == []


def test_the_stalled_job_count_reads_by_the_status_index(tmp_path):
    # #1526: a full scan of Gitea's job history froze whole rounds; only unfinished jobs may be read
    db = sqlite3.connect(make_db(tmp_path, [], OLD_JOBS + [WAITED]), uri=True)
    plan = " ".join(row[-1] for row in db.execute("explain query plan " + rg.STALLED, (NOW, NOW)))
    db.close()
    assert "USING INDEX IDX_action_run_job_status" in plan, plan


def test_a_window_of_only_failed_or_cancelled_jobs_is_not_stuck(tmp_path):
    jobs = [(1, 2, NOW - 900, NOW - 600), (1, 3, NOW - 500, NOW - 400)]  # one failed after 5 min, one cancelled
    db = make_db(tmp_path, [(1, "DILSHAN-2", 0, NOW - 30)], jobs)
    assert rg.problems(lambda m, p: [{"number": 1}], NOW, db) == []


def test_runners_the_docker_guard_paused_raise_no_offline_or_stuck_alarm(tmp_path):
    runners = [(1, "DILSHAN-2", 0, NOW - 3000), (2, "DILSHAN-3", 0, NOW - 3000), (3, "PRIVATE", 0, NOW - 30)]
    db = make_db(tmp_path, runners, [WAITED])  # a job waits, but no runner may take it while they are paused
    found = rg.problems(lambda m, p: [{"number": 1}], NOW, db, paused={"DILSHAN-2", "DILSHAN-3"})
    assert found == []


def test_paused_runners_come_from_the_docker_guards_state_file(tmp_path):
    state = tmp_path / "docker_guard_state.json"
    assert rg.paused_runners(state) == set()
    state.write_text('{"paused_by": "guard", "since": 1, "runners": ["DILSHAN-2"]}', encoding="utf-8")
    assert rg.paused_runners(state) == {"DILSHAN-2", "DILSHAN-3"}  # the pause disabled both tasks (#1703)
    state.write_text("{}", encoding="utf-8")
    assert rg.paused_runners(state, tmp_path / "none.json") == set()


def test_runners_the_battery_guard_paused_count_as_paused_too(tmp_path):
    docker, battery = tmp_path / "docker_guard_state.json", tmp_path / "battery_guard_state.json"
    battery.write_text('{"paused_by": "battery", "runners": ["DILSHAN-2", "DILSHAN-3"]}', encoding="utf-8")
    assert rg.paused_runners(docker, battery) == {"DILSHAN-2", "DILSHAN-3"}
    docker.write_text('{"paused_by": "plan", "runners": ["DILSHAN-3"]}', encoding="utf-8")
    battery.write_text('{"paused_by": null, "runners": [], "on_battery": true}', encoding="utf-8")
    both = {"DILSHAN-2", "DILSHAN-3"}  # a Docker pause holds both of its runners, see the tests below (#1703)
    assert rg.paused_runners(docker, battery) == both
    battery.write_text("", encoding="utf-8")  # a broken battery file hides nothing
    assert rg.paused_runners(docker, battery) == both
    docker.write_text("{}", encoding="utf-8")
    battery.write_text('{"paused_by": "battery", "runners": ["DILSHAN-3"]}', encoding="utf-8")
    assert rg.paused_runners(docker, battery) == {"DILSHAN-3"}  # the battery guard holds only the runners it names


def test_a_docker_pause_holds_a_runner_it_could_not_stop_because_it_was_already_down(tmp_path):
    """#1703: the pause disables both tasks but lists only the runners whose /End worked. The alarm holds both, so the
    guard must too: a runner left out turned `offline:` red that nothing could clear until the pause ended."""
    docker = tmp_path / "docker_guard_state.json"
    docker.write_text('{"paused_by": "guard", "since": 1, "runners": []}', encoding="utf-8")
    paused = rg.paused_runners(docker, tmp_path / "none.json")
    assert paused == {"DILSHAN-2", "DILSHAN-3"}
    runners = [(1, "DILSHAN-2", 0, NOW - 3000), (2, "DILSHAN-3", 0, NOW - 3000), (3, "PRIVATE", 0, NOW - 3000)]
    db = make_db(tmp_path, runners, [])
    # PRIVATE is not the Docker guard's: still red when it is really down
    assert keys(rg.problems(lambda m, p: [], NOW, db, paused=paused, draining=set())) == ["offline:PRIVATE"]


def test_a_docker_pause_left_only_in_the_bak_by_a_full_disk_still_holds_the_runners(tmp_path):
    docker = tmp_path / "docker_guard_state.json"
    (tmp_path / "docker_guard_state.json.bak").write_text('{"paused_by": "plan", "runners": ["DILSHAN-2"]}',
                                                          encoding="utf-8")
    assert rg.paused_runners(docker, tmp_path / "none.json") == {"DILSHAN-2", "DILSHAN-3"}
    assert docker.exists() is False  # read only: the guard owns the file


def test_no_docker_pause_or_a_broken_file_holds_nothing(tmp_path):
    docker = tmp_path / "docker_guard_state.json"
    for text in ('{"paused_by": null, "runners": ["DILSHAN-2"]}', '{"first_dead": 5}', "", "[1]"):
        docker.write_text(text, encoding="utf-8")
        assert rg.paused_runners(docker, tmp_path / "none.json") == set(), text
        assert docker.read_text(encoding="utf-8") == text  # never moved aside from here


def test_without_docker_rerun_on_the_pc_a_docker_pause_holds_only_its_listed_runners(tmp_path, monkeypatch):
    monkeypatch.setattr(rg, "DOCKER_RUNNERS", {})
    docker = tmp_path / "docker_guard_state.json"
    docker.write_text('{"paused_by": "plan", "runners": ["DILSHAN-3"]}', encoding="utf-8")
    assert rg.paused_runners(docker, tmp_path / "none.json") == {"DILSHAN-3"}


def drains(tmp_path, marks, now=NOW):
    mode = tmp_path / "light_mode_state.json"
    mode.write_text(json.dumps({"mode": "light", "capacity": {}, "pending": [], "draining": marks}), encoding="utf-8")
    return rg.draining_runners(mode, now)


def test_a_runner_draining_for_a_light_mode_restart_is_paused_not_offline(tmp_path):
    # #1703: gentle_runner.py gave DILSHAN-2 Ctrl+C and waits for its jobs; it last checked in 30 minutes ago
    draining = drains(tmp_path, {"DILSHAN-2": NOW + 3600})
    assert draining == {"DILSHAN-2"}
    runners = [(1, "DILSHAN-2", 0, NOW - 1800), (2, "DILSHAN-3", 0, NOW - 30)]
    db = make_db(tmp_path, runners, [(2, 1, NOW - 600, NOW - 300)])
    assert rg.problems(lambda m, p: [{"number": 1}], NOW, db, paused=set(), draining=draining) == []


def test_a_draining_runner_still_shows_fast_failures_and_a_stuck_office(tmp_path):
    # a drain only explains a quiet runner: it still runs jobs, so it is not paused for broken: or stuck
    fast_fails = [(1, 2, NOW - 400 - i, NOW - 390 - i) for i in range(4)]
    db = make_db(tmp_path, [(1, "DILSHAN-2", 0, NOW - 1800)], fast_fails)
    found = rg.problems(lambda m, p: [{"number": 1}], NOW, db, paused=set(), draining={"DILSHAN-2"})
    assert keys(found) == ["broken:DILSHAN-2"]
    (tmp_path / "quiet").mkdir()
    quiet = make_db(tmp_path / "quiet", [(1, "DILSHAN-2", 0, NOW - 1800)], [WAITED])
    found = rg.problems(lambda m, p: [{"number": 1}], NOW, quiet, paused=set(), draining={"DILSHAN-2"})
    assert keys(found) == ["stuck"]


def test_an_ended_or_broken_drain_mark_hides_nothing_so_a_real_outage_is_red(tmp_path):
    # the drain's end time passed (gentle_runner died mid-wait), or the mark is junk: offline within 10 minutes
    marks = {"DILSHAN-2": NOW - 1, "DILSHAN-3": "forever", "PRIVATE": True, "OLD": None}
    assert drains(tmp_path, marks) == set()
    assert drains(tmp_path, ["DILSHAN-2"]) == set()
    assert rg.draining_runners(tmp_path / "none.json", NOW) == set()
    (tmp_path / "broken.json").write_text("{", encoding="utf-8")
    assert rg.draining_runners(tmp_path / "broken.json", NOW) == set()
    db = make_db(tmp_path, [(1, "DILSHAN-2", 0, NOW - rg.OFFLINE - 60)], [])
    found = rg.problems(lambda m, p: [], NOW, db, paused=set(), draining=drains(tmp_path, marks))
    assert keys(found) == ["offline:DILSHAN-2"]


def test_a_mark_too_far_ahead_hides_nothing(tmp_path):
    # a hand edit or a bad write must not hide an outage for good: no mark lasts longer than gentle_runner writes
    longest = NOW + gr.WAIT + gr.DRAIN_MARGIN
    assert drains(tmp_path, {"DILSHAN-2": longest, "DILSHAN-3": longest + 1, "PRIVATE": 9_999_999_999}) == {"DILSHAN-2"}


def test_without_gentle_runner_on_the_pc_no_runner_counts_as_draining(tmp_path, monkeypatch):
    # office-tools gets scripts one by one: a missing gentle_runner.py runs no drain, so a stale mark hides nothing
    monkeypatch.setattr(rg, "gentle_runner", None)
    assert drains(tmp_path, {"DILSHAN-2": NOW + 600}) == set()


def test_problems_reads_drain_marks_from_its_own_state_file_only(tmp_path, monkeypatch):
    # the default read follows MODE_STATE, so the other tests never see a real mark on DILSHAN
    monkeypatch.setattr(rg, "MODE_STATE", tmp_path / "light_mode_state.json")
    db = make_db(tmp_path, [(1, "DILSHAN-2", 0, NOW - rg.OFFLINE - 60)], [])
    assert keys(rg.problems(lambda m, p: [], NOW, db, paused=set())) == ["offline:DILSHAN-2"]
    drains(tmp_path, {"DILSHAN-2": NOW + 600})
    assert rg.problems(lambda m, p: [], NOW, db, paused=set()) == []


def test_a_mark_left_by_a_gentle_runner_that_died_mid_wait_ends_by_itself(tmp_path):
    mode = tmp_path / "light_mode_state.json"
    left = tmp_path / "left_by_a_killed_run.json"

    class Died(Exception):
        pass

    class DiesWhileWaiting:
        def read_config(self, name):
            return "runner:\n  capacity: 10\n"

        def write_config(self, name, text):
            pass

        def find_pid(self, name):
            return 42

        def ctrl_c(self, pid):
            return True

        def is_alive(self, pid):
            left.write_bytes(mode.read_bytes())  # a killed session (like #1650) runs no cleanup: this file stays
            raise Died

    with pytest.raises(Died):
        gr.set_mode("light", 3, ["DILSHAN-2"], DiesWhileWaiting(), lambda s: None, mode, wall=lambda: NOW)
    assert rg.draining_runners(left, NOW + 60) == {"DILSHAN-2"}
    assert rg.draining_runners(left, NOW + gr.WAIT + gr.DRAIN_MARGIN) == set()
    assert rg.draining_runners(mode, NOW + 60) == set()  # an error, not a kill: the mark goes at once


def test_the_broken_runner_push_names_the_runbook_section_that_says_how_to_recover(tmp_path):
    fast_fails = [(1, 2, NOW - 400 - i, NOW - 390 - i) for i in range(4)]
    db = make_db(tmp_path, [(1, "DILSHAN-3", 0, NOW - 30)], fast_fails)
    (_, text), = rg.problems(lambda m, p: [], NOW, db)
    runbook = (pathlib.Path(__file__).parents[1] / "docs" / "office-runbook.md").read_text(encoding="utf-8")
    assert "docs/office-runbook.md" in text and f"'{rg.RUNBOOK_SECTION}'" in text
    assert f"\n### {rg.RUNBOOK_SECTION} (" in runbook

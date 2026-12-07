"""Runner guard (#1912): a fast failure counts toward broken only when no step of the job passed. Split from
test_office_pc_runner_guard.py, whose small copy of Gitea's tables it reuses."""

from tests.test_office_pc_runner_guard import NOW, make_db, rg

SUCCESS, FAILURE, SKIPPED = 1, 2, 4  # Gitea's step statuses


def test_fast_failures_after_a_step_passed_are_the_job_failing_not_the_runner(tmp_path):
    # A merge-conflict check, ruff or a changelog check fails in seconds on purpose, after checkout passed. A dead
    # Docker or runner fails before any step runs. Four PRs with a conflict must not call DILSHAN-3 broken.
    fast_fails = [(1, 2, NOW - 400 - i, NOW - 390 - i) for i in range(4)]
    steps = [s for n in range(1, 5) for s in ((n, SUCCESS), (n, FAILURE), (n, SKIPPED))]
    db = make_db(tmp_path, [(1, "DILSHAN-3", 0, NOW - 30)], fast_fails, steps)
    assert rg.problems(lambda m, p: [], NOW, db, paused=set(), draining=set()) == []


def test_only_fast_failures_where_no_step_passed_count_toward_broken(tmp_path):
    # 3 jobs failed in their own steps, 4 never got a step through (failed, skipped or none recorded): broken, by 4
    own = [(1, 2, NOW - 400 - i, NOW - 390 - i) for i in range(3)]
    dead = [(1, 2, NOW - 300 - i, NOW - 299 - i) for i in range(4)]
    steps = [(n, SUCCESS) for n in (1, 2, 3)] + [(4, FAILURE), (5, SKIPPED), (6, FAILURE), (6, SKIPPED)]
    db = make_db(tmp_path, [(1, "DILSHAN-3", 0, NOW - 30)], own + dead, steps)
    (key, text), = rg.problems(lambda m, p: [], NOW, db, paused=set(), draining=set())
    assert key == "broken:DILSHAN-3" and "failed 4 jobs" in text and "before any step passed" in text

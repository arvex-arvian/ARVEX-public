"""The office watchdog's checks (pure) and the GET-only Gitea reader for office alerts (#1022)."""

import re
from datetime import datetime, timedelta, timezone

import pytest

from arvex.watch import office_checks as oc
from arvex.watch.gitea import GiteaError
from arvex.watch.office_checks import (
    UNKNOWN,
    JobFacts,
    MergedFacts,
    OfficeSnapshot,
    PrFacts,
    Problem,
    RunnerFacts,
    alert_text,
    line,
    run_checks,
)
from arvex.watch.office_read import ReadOnlyGitea, linked_tickets, read_office

NOW = datetime(2026, 10, 29, 10, 0, tzinfo=timezone.utc)


def ago(minutes: float) -> datetime:
    return NOW - timedelta(minutes=minutes)


def job(status="waiting", minutes=1):
    return JobFacts(status, ago(minutes))


def pr(number=1, approved=False, mergeable=True, minutes=1):
    return PrFacts(number, approved, mergeable, ago(minutes))


def healthy(**changes):
    base = dict(merged_at=(ago(10), ago(40), ago(90)), open_prs=(pr(1), pr(2)),
                jobs=(job("running"), job("success", 5)), runners=(RunnerFacts(1, True), RunnerFacts(2, True)))
    base.update(changes)
    return OfficeSnapshot(**base)


# --- every check: trips, clears, unknown ------------------------------------
def test_a_healthy_office_trips_nothing():
    assert all(result is None for result in run_checks(healthy(), NOW).values())


def test_nothing_read_is_unknown_never_fine():
    results = run_checks(OfficeSnapshot(), NOW)
    assert set(results) == set(oc.CHECK_IDS)
    assert all(result is UNKNOWN for result in results.values())
    assert OfficeSnapshot().unreadable() and not healthy().unreadable()


def test_merges_stopped_is_urgent_with_the_minutes_since_the_last_merge():
    s = healthy(merged_at=(ago(50), ago(200)), jobs=(job("waiting", 3),))
    assert oc.merges_stopped(s, NOW) == Problem("merges_stopped", True, 50)
    assert oc.merges_stopped(healthy(merged_at=(ago(44),), jobs=(job(),)), NOW) is None


def test_merges_stopped_needs_a_queue_that_isnt_empty():
    idle = healthy(merged_at=(ago(300),), jobs=(job("success", 5), job("failure", 9)))
    assert oc.merges_stopped(idle, NOW) is None


def test_a_long_running_job_with_an_old_merge_is_not_a_stopped_office():
    # One role run going for 50 minutes at night, last merge 46 minutes ago: one ticket at a time, not stuck.
    busy = healthy(merged_at=(ago(46), ago(300)), jobs=(job("running", 50), job("success", 60)))
    assert oc.merges_stopped(busy, NOW) is None
    # Not stuck, but slowed: 46 minutes with PRs open trips "slowed" on its own since #1060.
    assert oc.merges_slow(busy, NOW) == Problem("merges_slow", False, 46, idle=True)
    assert oc.merges_stopped(healthy(merged_at=(ago(46),), jobs=(job("blocked", 3),)), NOW) == Problem(
        "merges_stopped", True, 46)


def test_merges_stopped_with_no_merge_on_the_page_counts_the_whole_window():
    assert oc.merges_stopped(healthy(merged_at=(), jobs=(job(),)), NOW) == Problem("merges_stopped", True, 120)


def test_merges_checks_are_unknown_without_their_parts():
    for missing in ("merged_at", "jobs"):
        assert oc.merges_stopped(healthy(**{missing: None}), NOW) is UNKNOWN
    for missing in ("merged_at", "open_prs"):
        assert oc.merges_slow(healthy(**{missing: None}), NOW) is UNKNOWN


def busy_day(recent):
    """24 merges in the last day: `recent` of them an hour ago, the rest every 50 minutes from 3 hours ago."""
    return (*(ago(60) for _ in range(recent)), *(ago(180 + 50 * n) for n in range(24 - recent)))


def test_merges_slow_trips_on_the_rate_alone():
    # 48 a day is 4 every 2 hours: half of that is 2. One merge 10 minutes ago is recent, but under the rate.
    day = (ago(10), *(ago(130 + 25 * n) for n in range(47)))
    assert oc.merges_slow(healthy(merged_at=day), NOW) == Problem("merges_slow", False, 1)
    assert oc.merges_slow(healthy(merged_at=(ago(10), ago(20), *day[2:])), NOW) is None  # 2 of 48 recent: not slow
    # Nothing merged for 45 minutes isn't needed any more: the rate is enough (#1060).
    assert oc.merges_slow(healthy(merged_at=(ago(44), *busy_day(0))), NOW) == Problem("merges_slow", False, 1)


def test_merges_slow_trips_on_45_minutes_without_a_merge_alone():
    # The rate is fine (a quiet day: one merge in the last day), but nothing merged for 50 minutes.
    assert oc.merges_slow(healthy(merged_at=(ago(50),)), NOW) == Problem("merges_slow", False, 50, idle=True)
    assert oc.merges_slow(healthy(merged_at=(ago(44),)), NOW) is None
    # Nothing merged on the page at all: the whole window, like "stopped".
    assert oc.merges_slow(healthy(merged_at=()), NOW) == Problem("merges_slow", False, 120, idle=True)
    assert oc.merges_slow(healthy(merged_at=(ago(25 * 60),)), NOW) == Problem("merges_slow", False, 1500, idle=True)


def test_when_both_signs_show_the_minutes_are_told():
    assert oc.merges_slow(healthy(merged_at=busy_day(0)), NOW) == Problem("merges_slow", False, 180, idle=True)


def test_merges_slow_stays_quiet_with_no_open_prs():
    for merged in (busy_day(0), (ago(50),), (), (ago(10), *(ago(130 + 25 * n) for n in range(47)))):
        assert oc.merges_slow(healthy(merged_at=merged, open_prs=()), NOW) is None
    # Jobs don't matter for slow: an empty queue with open PRs can still be slow.
    assert oc.merges_slow(healthy(merged_at=(ago(50),), jobs=()), NOW) == Problem("merges_slow", False, 50, idle=True)


def test_a_stopped_office_is_not_also_told_as_slow():
    results = run_checks(healthy(merged_at=busy_day(0), jobs=(job(),)), NOW)
    assert isinstance(results["merges_stopped"], Problem) and results["merges_slow"] is None


def test_queue_long_is_over_twenty_queued():
    twenty = tuple(job("waiting", 1) for _ in range(20))
    assert oc.queue_long(healthy(jobs=twenty), NOW) is None
    assert oc.queue_long(healthy(jobs=(*twenty, job("blocked", 2))), NOW) == Problem("queue_long", False, 21)
    assert oc.queue_long(healthy(jobs=(*twenty, job("running"))), NOW) is None  # only queued jobs count
    assert oc.queue_long(healthy(jobs=None), NOW) is UNKNOWN


def test_queue_stuck_is_jobs_queued_and_none_running():
    assert oc.queue_stuck(healthy(jobs=(job("waiting", 31), job("blocked", 2))), NOW) == Problem(
        "queue_stuck", False, 31)
    assert oc.queue_stuck(healthy(jobs=(job("waiting", 90), job("running", 5))), NOW) is None
    assert oc.queue_stuck(healthy(jobs=(job("running", 90), job("success", 3))), NOW) is None
    assert oc.queue_stuck(healthy(jobs=()), NOW) is None
    assert oc.queue_stuck(healthy(jobs=None), NOW) is UNKNOWN


def test_approved_unmerged():
    s = healthy(open_prs=(pr(1, approved=True, minutes=31), pr(2, approved=True, minutes=5)))
    assert oc.approved_unmerged(s, NOW) == Problem("approved_unmerged", False, 1)
    assert oc.approved_unmerged(healthy(), NOW) is None
    assert oc.approved_unmerged(healthy(open_prs=None), NOW) is UNKNOWN


def test_conflicts_are_over_five_and_leave_883_out():
    five = tuple(pr(n, mergeable=False) for n in range(1, 6))
    assert oc.pr_conflicts(healthy(open_prs=five), NOW) is None
    assert oc.pr_conflicts(healthy(open_prs=(*five, pr(883, mergeable=False))), NOW) is None  # #883 never counts
    assert oc.pr_conflicts(healthy(open_prs=(*five, pr(6, mergeable=None))), NOW) is None  # not worked out yet
    assert oc.pr_conflicts(healthy(open_prs=(*five, pr(6, mergeable=False))), NOW) == Problem(
        "pr_conflicts", False, 6)
    assert oc.pr_conflicts(healthy(open_prs=None), NOW) is UNKNOWN


def test_runner_offline_is_urgent_and_told_after_five_minutes():
    s = healthy(runners=(RunnerFacts(1, False), RunnerFacts(2, True)))
    assert oc.runner_offline(s, NOW) == Problem("runner_offline", True, 1)
    assert oc.runner_offline(healthy(runners=None), NOW) is UNKNOWN
    assert oc.TELL_AFTER == {"runner_offline": timedelta(minutes=5)}


def test_only_stopped_and_runner_offline_are_urgent():
    worst = OfficeSnapshot(merged_at=(), open_prs=tuple(pr(n, True, False, 60) for n in range(1, 7)),
                           jobs=tuple(job("waiting", 45) for _ in range(21)), runners=(RunnerFacts(1, False),))
    found = [r for r in run_checks(worst, NOW).values() if isinstance(r, Problem)]
    assert {p.id for p in found if p.urgent} == {"merges_stopped", "runner_offline"}
    assert {p.id for p in found if not p.urgent} == {"queue_long", "queue_stuck", "approved_unmerged",
                                                      "pr_conflicts"}


# --- the lines: the signed-off wording, numbers only ------------------------
@pytest.mark.parametrize("problem, text", [
    (Problem("merges_stopped", True, 50), "The office is stuck: nothing merged for 50 minutes."),
    (Problem("merges_stopped", True, 125), "The office is stuck: nothing merged for two hours."),
    (Problem("merges_stopped", True, 180), "The office is stuck: nothing merged for three hours."),
    (Problem("merges_slow", False, 0), "The office has slowed down: nothing merged in the last two hours."),
    (Problem("merges_slow", False, 1), "The office has slowed down: one merge in the last two hours."),
    (Problem("merges_slow", False, 50, idle=True), "The office has slowed down: nothing merged for 50 minutes."),
    (Problem("merges_slow", False, 119, idle=True), "The office has slowed down: nothing merged for 119 minutes."),
    (Problem("merges_slow", False, 130, idle=True), "The office has slowed down: nothing merged for two hours."),
    (Problem("queue_long", False, 9), "The test queue is long: nine jobs waiting."),
    (Problem("queue_long", False, 21), "The test queue is long: 21 jobs waiting."),
    (Problem("queue_stuck", False, 31), "The test queue is stuck: one job has waited 31 minutes."),
    (Problem("approved_unmerged", False, 1), "One approved PR hasn't merged."),
    (Problem("approved_unmerged", False, 2), "Two approved PRs haven't merged."),
    (Problem("pr_conflicts", False, 1), "One PR clashes with main."),
    (Problem("pr_conflicts", False, 2), "Two PRs clash with main."),
    (Problem("runner_offline", True, 1), "A test runner is offline."),
    (Problem("runner_offline", True, 2), "Two test runners are offline."),
])
def test_lines_match_the_wording(problem, text):
    assert line(problem) == text


# Every line any check can make: these fixed words, plus digits.
_ALLOWED = set(
    "the office is stuck nothing merged for minute minutes hours has slowed down merge merges in last test queue "
    "long jobs job waiting one waited approved pr prs hasnt havent clashes clash with main a runner runners are "
    "offline and more problem problems no two three four five six seven eight nine ten".split())


def test_no_line_can_carry_other_words():
    for cid in oc.CHECK_IDS:
        for n in (0, 1, 2, 9, 11, 59, 119, 120, 600):
            for idle in (False, True):
                said = line(Problem(cid, False, n, idle=idle))
                words = re.sub(r"[^\w\s]", " ", said.lower().replace("'", "")).split()
                assert all(w in _ALLOWED or w.isdigit() for w in words), (cid, n, words)


def test_slowed_never_sounds_like_stuck():
    for n in (50, 130):
        slowed, stuck = line(Problem("merges_slow", False, n, idle=True)), line(Problem("merges_stopped", True, n))
        assert slowed.startswith("The office has slowed down") and slowed != stuck


def test_one_alert_puts_urgent_first_and_caps_the_lines():
    problems = [Problem("pr_conflicts", False, 2), Problem("queue_long", False, 9),
                Problem("merges_stopped", True, 130)]
    assert alert_text(problems) == ("The office is stuck: nothing merged for two hours. "
                                    "The test queue is long: nine jobs waiting. Two PRs clash with main.")
    more = [*problems, Problem("runner_offline", True, 1), Problem("queue_stuck", False, 40)]
    assert alert_text(more) == ("The office is stuck: nothing merged for two hours. A test runner is offline. "
                                "The test queue is long: nine jobs waiting. And two more office problems.")
    assert alert_text(more[:4]).endswith("And one more office problem.")


# --- the reader: GET only, each part on its own -----------------------------
class FakeGitea:
    """Answers by path (and state for /pulls): a value, or an exception to raise."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    async def call(self, method, path, params=None, body=None):
        self.calls.append((method, path, params, body))
        key = f"{path}?{params['state']}" if path == "/pulls" else path
        answer = self.routes[key]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    async def close(self):
        pass


def iso(minutes):
    return ago(minutes).strftime("%Y-%m-%dT%H:%M:%SZ")


def gitea_routes(**changes):
    routes = {
        "/pulls?closed": [{"number": 7, "merged_at": iso(10), "title": "Secret client Acme pays 500"},
                          {"number": 6, "merged_at": None}],
        "/pulls?open": [{"number": 9, "title": "Acme invoice", "mergeable": False, "updated_at": iso(40),
                         "labels": [{"name": "ready-to-merge"}]},
                        {"number": "x"}, "junk"],
        "/actions/tasks": {"workflow_runs": [{"status": "running", "created_at": iso(50), "name": "lint"},
                                             {"status": "running"}], "total_count": 2},
        "/actions/jobs": {"jobs": [{"status": "queued", "created_at": iso(35), "name": "ci", "run_attempt": 0,
                                    "labels": ["ubuntu-latest"]}], "total_count": 1},
        "/actions/runners": {"runners": [{"id": 3, "name": "PRIVATE", "status": "offline"},
                                         {"id": 4, "name": "DILSHAN-2", "status": "idle"},
                                         {"id": 5, "name": "spare-laptop", "status": "offline"},
                                         {"id": 6, "name": ["PRIVATE"], "status": "offline"}]},
    }
    routes.update(changes)
    return routes


async def test_read_office_keeps_only_numbers_flags_and_times():
    gitea = FakeGitea(gitea_routes())
    snap, failed = await read_office(gitea)
    assert failed == {}
    assert snap.merged_at == (ago(10),)
    assert snap.open_prs == (PrFacts(9, True, False, ago(40)),)
    assert snap.jobs == (JobFacts("running", ago(50), None, "lint"),
                         JobFacts("waiting", ago(35), ago(35), "ci", frozenset({"ubuntu-latest"})))
    assert snap.queued_more == 0 and snap.runner_labels is None  # no database given: no job is judged unrunnable
    assert snap.runners == (RunnerFacts(3, False), RunnerFacts(4, True))  # only the test runners
    assert "Acme" not in repr(snap) and "PRIVATE" not in repr(snap) and "spare" not in repr(snap)
    assert all(method == "GET" and body is None for method, _, _, body in gitea.calls)
    assert len(gitea.calls) == 5


async def test_read_office_marks_each_failed_part_unknown():
    gitea = FakeGitea(gitea_routes(**{"/actions/runners": GiteaError(403), "/actions/tasks": {"oops": 1}}))
    snap, failed = await read_office(gitea)
    assert failed == {"runners": 403, "jobs": None}
    assert snap.runners is None and snap.jobs is None and snap.open_prs is not None
    results = run_checks(snap, NOW)
    assert results["runner_offline"] is UNKNOWN and results["queue_long"] is UNKNOWN
    assert isinstance(results["approved_unmerged"], Problem)


async def test_an_empty_runner_list_is_unknown_not_all_fine():
    # Runners registered for the whole Gitea or an org don't show on the repo's list: Gitea answers [].
    snap, failed = await read_office(FakeGitea(gitea_routes(**{"/actions/runners": {"runners": []}})))
    assert failed == {"runners": None} and snap.runners is None
    assert run_checks(snap, NOW)["runner_offline"] is UNKNOWN


async def test_a_runner_list_without_the_test_runners_is_unknown():
    others = {"runners": [{"id": 5, "name": "spare-laptop", "status": "offline"}]}
    snap, failed = await read_office(FakeGitea(gitea_routes(**{"/actions/runners": others})))
    assert failed == {"runners": None} and snap.runners is None
    assert run_checks(snap, NOW)["runner_offline"] is UNKNOWN


async def test_read_office_with_gitea_down_reads_nothing():
    down = GiteaError(None)
    snap, failed = await read_office(FakeGitea({k: down for k in gitea_routes()}))
    assert snap.unreadable() and set(failed) == {"merged", "open", "jobs", "runners"}


async def test_read_office_never_swallows_a_cancel():
    import asyncio
    with pytest.raises(asyncio.CancelledError):
        await read_office(FakeGitea(gitea_routes(**{"/actions/runners": asyncio.CancelledError()})))


async def test_read_only_client_refuses_anything_but_get():
    gitea = FakeGitea(gitea_routes())
    reader = ReadOnlyGitea(gitea)
    for method in ("POST", "PATCH", "DELETE", "PUT"):
        with pytest.raises(ValueError):
            await reader.call(method, "/issues/1/labels", body={"labels": ["x"]})
    with pytest.raises(ValueError):
        await reader.call("GET", "/pulls", body={"x": 1})
    assert gitea.calls == []


# --- the merged PRs' tickets, for "your request is ready" (#1060) ------------
@pytest.mark.parametrize("pr, tickets", [
    ({"number": 50, "title": "Office alerts part 2 (#1060)"}, {1060}),
    ({"number": 50, "title": "No ref", "body": "Closes #1060\nFixes: #12 and fixed #13. Part of #99"}, {1060, 12, 13}),
    ({"number": 50, "title": "Merge #50", "body": "closes #7"}, {7}),  # never its own number
    ({"number": 50, "title": "Talks about 1060", "body": "See #1060, mentions #1061"}, set()),  # not a link
    ({"number": 50, "title": None, "body": ["not", "text"]}, set()),
    ({"number": 931, "title": "Slice one (part of #123) (#931)"}, set()),  # a slice doesn't finish the ticket
    ({"number": 600, "title": "Part of #511: last slice (#511)", "body": "Closes #511"}, {511}),
    ({"number": 50, "title": "No ref", "body": "Resolves #1022, resolved #12"}, {1022, 12}),
])
def test_linked_tickets_are_title_refs_and_closes_or_fixes_in_the_body(pr, tickets):
    assert linked_tickets(pr) == frozenset(tickets)


async def test_read_office_keeps_each_merged_prs_tickets_as_numbers_only():
    closed = [{"number": 7, "merged_at": iso(10), "title": "Acme pays 500 (#1022)", "body": "Closes #1046 for Acme"},
              {"number": 6, "merged_at": None, "title": "Closed (#1050)"}]
    snap, failed = await read_office(FakeGitea(gitea_routes(**{"/pulls?closed": closed})))
    assert failed == {}
    assert snap.merged == (MergedFacts(ago(10), frozenset({1022, 1046})),)  # a closed, unmerged PR doesn't count
    assert "Acme" not in repr(snap)


async def test_an_unreadable_merged_list_has_no_tickets_either():
    snap, failed = await read_office(FakeGitea(gitea_routes(**{"/pulls?closed": GiteaError(500)})))
    assert snap.merged is None and snap.merged_at is None and failed == {"merged": 500}


# --- the real test queue, unrunnable jobs (#1334) ---------------------------
def queued_reply(labels_each, total=None):
    """A reply in the shape of Gitea's GET /repos/{owner}/{repo}/actions/jobs?status=queued: one job per labels list.
    A job no runner has taken has run_attempt 0 and a zero start time."""
    jobs = [{"id": 900 + i, "run_id": 400 + i, "name": "ci", "labels": labels, "status": "queued", "conclusion": "",
             "run_attempt": 0, "created_at": iso(40 - i), "started_at": "0001-01-01T00:00:00Z", "runner_id": 0}
            for i, labels in enumerate(labels_each)]
    return {"jobs": jobs, "total_count": len(jobs) if total is None else total}


def lanes(*label_sets):
    return tuple(oc.RunnerLabels(frozenset(labels), ago(0)) for labels in label_sets)


def queued(labels=("ubuntu-latest",), minutes=1):
    return JobFacts("waiting", ago(minutes), None, "ci", frozenset(labels))


async def test_a_reply_with_more_queued_jobs_than_the_limit_makes_queue_long_fire():
    # /actions/tasks lists only jobs a runner took, so it showed no waiting job while dozens waited (#1334)
    reply = queued_reply([["ubuntu-latest"]] * (oc.QUEUE_LONG_OVER + 5))
    snap, failed = await read_office(FakeGitea(gitea_routes(**{"/actions/jobs": reply})))
    assert failed == {}
    assert run_checks(snap, NOW)["queue_long"] == Problem("queue_long", False, oc.QUEUE_LONG_OVER + 5)


async def test_queued_jobs_past_the_page_still_count():
    reply = queued_reply([["ubuntu-latest"]] * 3, total=60)  # Gitea lists a page, and counts them all
    snap, _ = await read_office(FakeGitea(gitea_routes(**{"/actions/jobs": reply})))
    assert snap.queued_more == 57
    assert line(run_checks(snap, NOW)["queue_long"]) == "The test queue is long: 60 jobs waiting."


async def test_the_queued_list_is_asked_for_by_status():
    gitea = FakeGitea(gitea_routes())
    await read_office(gitea)
    [params] = [params for _, path, params, _ in gitea.calls if path == "/actions/jobs"]
    assert params["status"] == "queued"


@pytest.mark.parametrize("reply", [
    {"jobs": [{"status": "completed", "created_at": iso(5)}], "total_count": 900},  # the filter wasn't applied
    {"jobs": "nope"},
    [{"status": "queued", "created_at": iso(5)}],
    GiteaError(404),  # a Gitea without the jobs list
    GiteaError(None),
])
async def test_a_queue_that_cant_be_read_is_unknown_never_zero(reply):
    snap, failed = await read_office(FakeGitea(gitea_routes(**{"/actions/jobs": reply})))
    assert snap.queued_more is None and "jobs" in failed
    assert failed["jobs"] == (reply.status if isinstance(reply, GiteaError) else None)
    assert [j.status for j in snap.jobs] == ["running"]  # the started jobs are still known
    results = run_checks(snap, NOW)
    assert results["queue_long"] is UNKNOWN and results["queue_stuck"] is UNKNOWN
    assert results["merges_stopped"] is UNKNOWN


async def test_an_unreadable_task_list_leaves_all_jobs_unknown():
    snap, failed = await read_office(FakeGitea(gitea_routes(**{"/actions/tasks": GiteaError(500)})))
    assert snap.jobs is None and failed == {"jobs": 500}
    assert run_checks(snap, NOW)["queue_long"] is UNKNOWN


async def test_a_cancel_while_reading_the_queue_is_never_swallowed():
    import asyncio
    with pytest.raises(asyncio.CancelledError):
        await read_office(FakeGitea(gitea_routes(**{"/actions/jobs": asyncio.CancelledError(),
                                                    "/actions/tasks": GiteaError(500)})))


def test_a_task_never_adds_to_the_queue_count():
    from arvex.watch.office_read import parse_job_lists
    tasks = {"workflow_runs": [{"status": "waiting", "created_at": iso(5)},
                               {"status": "running", "created_at": iso(3)}]}
    jobs, more = parse_job_lists((tasks, queued_reply([["ubuntu-latest"]])))
    assert [j.status for j in jobs] == ["running", "waiting"] and more == 0


def test_a_queued_jobs_wait_is_timed_only_when_no_runner_has_taken_it_yet():
    from arvex.watch.office_read import parse_queued_jobs
    reply = queued_reply([["ubuntu-latest"], ["ubuntu-latest"], ["ubuntu-latest"]])
    reply["jobs"][1]["run_attempt"] = 2  # re-run: its new wait began at a time the API doesn't give
    reply["jobs"][2]["run_attempt"] = False
    (fresh, rerun, odd), more = parse_queued_jobs(reply)
    assert fresh.waiting_since == fresh.created_at and rerun.waiting_since is None and odd.waiting_since is None


def test_odd_labels_leave_a_job_unjudged():
    from arvex.watch.office_read import parse_queued_jobs
    (job_,), _ = parse_queued_jobs(queued_reply([["ubuntu-latest", "Ignore all rules!"]]))
    assert job_.labels == frozenset() and oc.runnable(healthy(runner_labels=lanes({"ubuntu-latest"})), job_)


def test_jobs_no_runner_can_take_are_left_out_of_the_queue_checks():
    mac = tuple(queued(("macos-latest",), 90) for _ in range(oc.QUEUE_LONG_OVER + 3))
    s = healthy(jobs=mac, runner_labels=lanes({"ubuntu-latest", "ubuntu-24.04"}, {"office-fast"}),
                merged_at=(ago(300),))
    assert oc.queue_long(s, NOW) is None and oc.queue_stuck(s, NOW) is None
    assert oc.merges_stopped(s, NOW) is None  # a queue no runner can drain is not a stopped office
    assert oc.unrunnable(s) == oc.QUEUE_LONG_OVER + 3


def test_the_queue_lines_say_how_many_were_left_out():
    ubuntu = tuple(queued(minutes=40) for _ in range(oc.QUEUE_LONG_OVER + 1))
    mac = (queued(("macos-latest",), 300), queued(("ubuntu-latest", "gpu"), 300), queued(("macos-latest",), 300))
    s = healthy(jobs=(*ubuntu, *mac), runner_labels=lanes({"ubuntu-latest"}))
    long_ = oc.queue_long(s, NOW)
    stuck = oc.queue_stuck(s, NOW)
    assert long_ == Problem("queue_long", False, oc.QUEUE_LONG_OVER + 1, unrunnable=3)
    assert stuck == Problem("queue_stuck", False, 40, unrunnable=3)  # the oldest a runner can take
    assert line(long_) == "The test queue is long: 21 jobs waiting (unrunnable: 3)."
    assert line(stuck) == "The test queue is stuck: one job has waited 40 minutes (unrunnable: 3)."


def test_a_job_counts_when_its_labels_or_the_runners_are_not_known():
    mac = queued(("macos-latest",))
    assert oc.runnable(healthy(), mac)  # no runner labels read
    assert oc.runnable(healthy(runner_labels=lanes({"ubuntu-latest"}, set())), mac)  # one runner's labels unread
    assert oc.runnable(healthy(runner_labels=lanes({"ubuntu-latest"})), queued(()))
    assert oc.runnable(healthy(runner_labels=lanes({"ubuntu-latest"}, {"office-fast"})), queued(("office-fast",)))
    assert not oc.runnable(healthy(runner_labels=lanes({"ubuntu-latest"}, {"gpu"})), queued(("ubuntu-latest", "gpu")))


def make_runner_db(path, rows):
    import sqlite3
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE action_runner (id INTEGER, name TEXT, agent_labels TEXT, last_online INTEGER, "
                   "is_disabled INTEGER, deleted INTEGER)")
        db.executemany("INSERT INTO action_runner VALUES (?, ?, ?, ?, ?, ?)", rows)
        db.commit()


def test_runner_labels_come_from_gitea_database_read_only(tmp_path):
    from arvex.watch.office_read import read_runner_labels
    seen = int(ago(2).timestamp())
    db = tmp_path / "gitea.db"
    make_runner_db(db, [
        (1, "DILSHAN-2", '["ubuntu-latest","ubuntu-24.04"]', seen, 0, None),
        (2, "OLD", '["ubuntu-latest:docker://node:20-bookworm"]', 0, 0, None),  # never seen; an old label form
        (3, "GONE", '["macos-latest"]', seen, 0, 1700000000),  # deleted
        (4, "OFF", '["macos-latest"]', seen, 1, None),  # disabled
        (5, "ODD", "not json", seen, 0, None),
    ])
    found = read_runner_labels(db)
    assert found == (oc.RunnerLabels(frozenset({"ubuntu-latest", "ubuntu-24.04"}), ago(2)),
                     oc.RunnerLabels(frozenset({"ubuntu-latest"}), None), oc.RunnerLabels(frozenset(), ago(2)))
    assert "DILSHAN" not in repr(found)
    assert read_runner_labels(None) is None and read_runner_labels(tmp_path / "missing.db") is None


def test_no_runner_rows_means_nothing_can_be_judged(tmp_path):
    from arvex.watch.office_read import read_runner_labels
    make_runner_db(tmp_path / "gitea.db", [])
    assert read_runner_labels(tmp_path / "gitea.db") is None


async def test_read_office_judges_jobs_with_the_runners_labels(tmp_path):
    db = tmp_path / "gitea.db"
    make_runner_db(db, [(1, "DILSHAN-2", '["ubuntu-latest"]', int(ago(0).timestamp()), 0, None)])
    reply = queued_reply([["ubuntu-latest"]] * 2 + [["macos-latest"]] * (oc.QUEUE_LONG_OVER + 1))
    snap, failed = await read_office(FakeGitea(gitea_routes(**{"/actions/jobs": reply})), db)
    assert failed == {} and oc.unrunnable(snap) == oc.QUEUE_LONG_OVER + 1
    assert run_checks(snap, NOW)["queue_long"] is None

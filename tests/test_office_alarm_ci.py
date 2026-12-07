"""The office alarm's CI and review-desk checks (#1152): main red, the review desk reviewing nothing. Fake Gitea, fake
ntfy, fake clock (tests/test_office_alarm.py's); no network, no sleeping."""

from datetime import timedelta

import pytest

from arvex.notify import Urgency
from arvex.watch.alarm_checks import AlarmSnapshot, alarm_text, run_alarm_checks
from arvex.watch.alarm_checks_ci import MainCi, ReviewRun, main_red, reviews_paused
from arvex.watch.gitea import GiteaError
from arvex.watch.office_checks import UNKNOWN, Problem
from arvex.watch.office_read_alarm_ci import (
    NIGHTLY_EVENTS,
    parse_main_ci,
    parse_prs_waiting,
    parse_reviewed,
    parse_scope_done,
    read_review_runs,
)
from arvex.watch.office_read_base import ReadOnlyGitea
from scripts.office_alarm_ci import cut_at_quiet_runs
from tests.test_office_alarm import NOW, TOPIC, World, iso

SCOPE_OK = {"name": "scope", "status": "completed", "conclusion": "success"}
REVIEWED = [SCOPE_OK, {"name": "review", "status": "completed", "conclusion": "success"},
            {"name": "follow-up", "status": "completed", "conclusion": "success"}]
SKIPPED = [SCOPE_OK, {"name": "review", "status": "completed", "conclusion": "skipped"},
           {"name": "follow-up", "status": "completed", "conclusion": "skipped"}]
QUIET = "Mon-Fri 09:00-17:00 Australia/Melbourne"  # NOW is Monday 14:00 in Melbourne: inside it


def ago(minutes):
    return NOW - timedelta(minutes=minutes)


def ci_run(run_id, conclusion, finished_minutes_ago, branch="main", event="schedule"):
    return {"id": run_id, "head_branch": branch, "event": event, "conclusion": conclusion,
            "completed_at": iso(ago(finished_minutes_ago))}


def snap(**kw):
    base = {"paused": False, "autopilot": True, "prs_waiting": 1, "review_runs": (), "main_ci": MainCi(None)}
    return AlarmSnapshot(True, **{**base, **kw})


def runs(*rows):
    """(minutes ago, reviewed) -> ReviewRun"""
    return tuple(ReviewRun(ago(m), reviewed) for m, reviewed in rows)


@pytest.fixture
def world(tmp_path):
    w = World(tmp_path)
    w.gitea.prs = [{"number": 5, "draft": False, "labels": []}]
    w.alerts(last_ok_minutes=1)  # ARVEX tells the seven office_checks (an open PR trips merges_slow): not these
    return w


def desk(world, *rows):
    """The review desk's runs in Gitea: (id, minutes before the world's now, jobs or a GiteaError[, conclusion])."""
    world.gitea.review_runs = [{"id": i, "created_at": iso(world.now - timedelta(minutes=m)),
                                "conclusion": rest[0] if rest else "success"} for i, m, _, *rest in rows]
    world.gitea.review_jobs = {i: jobs for i, _, jobs, *_ in rows}


# -- main_red: the pure check


def test_main_red_is_quiet_at_29_minutes_and_tells_at_30():
    assert main_red(snap(main_ci=MainCi(ago(29))), NOW) is None
    assert main_red(snap(main_ci=MainCi(ago(30))), NOW) == Problem("main_red", False, 30)


def test_main_green_is_fine_and_unread_is_unknown():
    assert main_red(snap(main_ci=MainCi(None)), NOW) is None
    assert main_red(snap(main_ci=None), NOW) is UNKNOWN


def test_parse_main_ci_counts_the_red_streak_from_its_oldest_red_run():
    answer = {"workflow_runs": [ci_run(4, "failure", 5), ci_run(3, "failure", 40), ci_run(2, "success", 90)]}
    assert parse_main_ci(answer) == MainCi(ago(40))


def test_parse_main_ci_a_green_re_run_of_the_red_run_clears_it():
    answer = {"workflow_runs": [ci_run(4, "success", 1), ci_run(3, "failure", 40)]}
    assert parse_main_ci(answer) == MainCi(None)


def test_parse_main_ci_ignores_cancelled_skipped_and_pr_runs():
    answer = {"workflow_runs": [ci_run(9, "cancelled", 1), ci_run(8, "skipped", 1),
                                ci_run(6, "success", 1, branch="office/issue-5"),
                                ci_run(5, "success", 1, event="pull_request"), ci_run(4, "failure", 45)]}
    assert parse_main_ci(answer) == MainCi(ago(45))


def test_an_old_push_or_a_manual_run_never_stands_in_for_the_scheduled_run():
    # #2372: a push to main starts no CI run, so only the scheduled full run says how main is
    answer = {"workflow_runs": [ci_run(12, "success", 5, event="push"),
                                ci_run(13, "success", 4, event="workflow_dispatch"),
                                ci_run(11, "failure", 40), ci_run(10, "success", 600)]}
    assert parse_main_ci(answer) == MainCi(ago(40))
    assert parse_main_ci({"workflow_runs": [ci_run(12, "failure", 5, event="push")]}) is None
    assert NIGHTLY_EVENTS == frozenset({"schedule"})


def test_a_green_nightly_run_after_a_red_one_clears_it():
    nightly = {"workflow_runs": [ci_run(13, "success", 1), ci_run(11, "failure", 40)]}
    assert parse_main_ci(nightly) == MainCi(None)


@pytest.mark.parametrize("rows", [
    [ci_run(101, "", 0), ci_run(100, "success", 90)],  # the red 101 re-running: it keeps its id, with no conclusion
    [ci_run(102, "failure", 5), ci_run(101, "", 0), ci_run(100, "success", 90)],  # a streak's oldest red re-running
    [ci_run(101, None, 0), ci_run(100, "failure", 40)]])
def test_parse_main_ci_with_an_unfinished_run_above_the_last_green_one_is_unknown(rows):
    assert parse_main_ci({"workflow_runs": rows}) is None


def test_parse_main_ci_an_unfinished_run_below_a_green_one_changes_nothing():
    answer = {"workflow_runs": [ci_run(102, "success", 1), ci_run(101, "", 0), ci_run(100, "failure", 90)]}
    assert parse_main_ci(answer) == MainCi(None)


@pytest.mark.parametrize("answer", [None, {"workflow_runs": []}, {"workflow_runs": [ci_run(1, "success", 1, "x")]},
                                    {"workflow_runs": [{"id": 1, "head_branch": "main", "event": "schedule",
                                                        "conclusion": "failure"}]}])
def test_parse_main_ci_with_nothing_to_judge_is_unknown(answer):
    assert parse_main_ci(answer) is None


# -- reviews_paused: the pure check


def test_reviews_paused_is_quiet_at_59_minutes_and_tells_at_60():
    assert reviews_paused(snap(review_runs=runs((59, False), (20, False))), NOW) is None
    assert reviews_paused(snap(review_runs=runs((60, False), (20, False))), NOW) == Problem("reviews_paused", False, 60)


def test_one_review_since_the_streak_began_clears_it():
    assert reviews_paused(snap(review_runs=runs((90, False), (30, True), (10, False))), NOW) is None


def test_a_real_pause_or_autopilot_off_leaves_it_to_their_own_checks():
    stalled = runs((90, False), (10, False))
    assert reviews_paused(snap(review_runs=stalled, paused=True), NOW) is None
    assert reviews_paused(snap(review_runs=stalled, autopilot=False), NOW) is None
    assert reviews_paused(snap(review_runs=stalled, prs_waiting=0), NOW) is None


@pytest.mark.parametrize("kw", [{"paused": None}, {"autopilot": None}, {"prs_waiting": None}, {"review_runs": None},
                                {"review_runs": runs((90, False), (10, None))}])
def test_reviews_paused_with_a_part_unread_is_unknown(kw):
    assert reviews_paused(snap(**{"review_runs": runs((90, False)), **kw}), NOW) is UNKNOWN


def test_both_are_unknown_while_gitea_is_down():
    down = AlarmSnapshot(False, paused=False, autopilot=True, prs_waiting=1, main_ci=MainCi(ago(90)),
                         review_runs=runs((90, False)))
    results = run_alarm_checks(down, NOW)
    assert results["main_red"] is UNKNOWN and results["reviews_paused"] is UNKNOWN


def test_parse_reviewed_reads_what_the_scope_job_decided():
    assert parse_reviewed({"jobs": REVIEWED}) is True
    assert parse_reviewed({"jobs": SKIPPED}) is False
    assert parse_reviewed({"jobs": [{**j, "conclusion": "skipped"} for j in REVIEWED]}) is False  # whole run skipped
    assert parse_reviewed({"jobs": [{**SCOPE_OK, "status": "in_progress", "conclusion": ""}, *SKIPPED[1:]]}) is None
    assert parse_reviewed({"jobs": [{**SCOPE_OK, "conclusion": "failure"}, *SKIPPED[1:]]}) is None
    assert parse_reviewed({"jobs": []}) is None and parse_reviewed(None) is None


def test_prs_waiting_leaves_out_prs_from_forks():
    def pr(head):
        return {"draft": False, "labels": [], "base": {"repo": {"full_name": "arvex/ARVEX"}}, "head": {"repo": head}}
    prs = [pr({"full_name": "arvex/ARVEX"}), pr({"full_name": "someone/ARVEX"}), pr(None),
           {"draft": False, "labels": []}]  # the last names no base: counted
    assert parse_prs_waiting(prs) == 2


def test_prs_waiting_leaves_out_drafts_and_prs_with_a_verdict():
    prs = [{"draft": False, "labels": []}, {"draft": True, "labels": []},
           {"draft": False, "labels": [{"name": "ready-to-merge"}]},
           {"draft": False, "labels": [{"name": "changes-requested"}]}]
    assert parse_prs_waiting(prs) == 1 and parse_prs_waiting({"oops": 1}) is None


def test_a_quiet_hours_run_that_did_no_review_ends_the_streak():
    stalled = snap(review_runs=runs((90, False), (30, True), (10, None)), quiet_setting=QUIET)
    assert cut_at_quiet_runs(stalled).review_runs == runs((10, None), (30, True))
    assert cut_at_quiet_runs(snap(review_runs=runs((90, False)), quiet_setting="off")).review_runs == runs((90, False))
    assert cut_at_quiet_runs(snap(review_runs=runs((90, False)), quiet_setting="")).review_runs == ()  # the default
    assert cut_at_quiet_runs(snap(review_runs=runs((90, False)), quiet_setting=None)).review_runs is None


def at(hh, mm):
    """Monday 2 Nov 2026 at hh:mm in Melbourne (NOW is 14:00 there)."""
    return NOW + timedelta(hours=hh - 14, minutes=mm)


def test_a_streak_never_reaches_into_quiet_hours_and_counts_from_its_first_run_after_them():
    # 08:58 was created before 09:00, so it isn't quiet by its time; the 09:05 skip is, and ends the streak there
    morning = (ReviewRun(at(8, 0), False), ReviewRun(at(8, 58), False), ReviewRun(at(9, 5), False))
    assert reviews_paused(cut_at_quiet_runs(snap(review_runs=morning, quiet_setting=QUIET)), at(9, 58)) is None
    evening = (ReviewRun(at(16, 55), False), ReviewRun(at(17, 5), False), ReviewRun(at(18, 0), False))
    s = cut_at_quiet_runs(snap(review_runs=evening, quiet_setting=QUIET))
    assert reviews_paused(s, at(18, 4)) is None
    assert reviews_paused(s, at(18, 5)) == Problem("reviews_paused", False, 60)


def test_a_run_whose_scope_decided_in_quiet_hours_ends_the_streak_with_no_run_after_it():
    straddling = (ReviewRun(at(8, 0), False), ReviewRun(at(8, 58), False, at(9, 1)))  # created 08:58, skipped 09:01
    assert reviews_paused(cut_at_quiet_runs(snap(review_runs=straddling, quiet_setting=QUIET)), at(9, 58)) is None


def test_parse_scope_done_is_when_the_scope_job_finished():
    assert parse_scope_done({"jobs": [*SKIPPED[1:], {**SCOPE_OK, "completed_at": iso(at(9, 1))}]}) == at(9, 1)
    assert parse_scope_done({"jobs": SKIPPED}) is None and parse_scope_done(None) is None


def test_the_lines_are_fixed_words_and_one_number():
    text = alarm_text([Problem("main_red", False, 40), Problem("reviews_paused", False, 75)], [])
    assert text == ("CI on main has been red for 40 minutes. "
                    "The review desk has reviewed nothing for 75 minutes while PRs wait.")
    assert alarm_text([], ["main_red", "reviews_paused"]) == (
        "Back to normal: CI on main is green. Back to normal: the review desk is reviewing again.")


# -- through a whole run


async def test_main_red_is_pushed_once_an_hour_then_back_to_normal(world):
    world.gitea.prs = []  # no PR waiting: nothing else trips once ARVEX's last poll is an hour old
    world.gitea.nightly_runs = [ci_run(2, "failure", 31), ci_run(1, "success", 90)]
    out = await world.run()
    assert "main_red" in out
    [(text, urgency)] = world.ntfy.sent
    assert text == "CI on main has been red for 31 minutes." and urgency is not Urgency.URGENT
    for _ in range(11):  # 5 ... 55 minutes later: still red, not told again
        await world.run(5)
    assert len(world.ntfy.sent) == 1
    await world.run(5)
    assert len(world.ntfy.sent) == 2  # an hour on, once more
    world.gitea.nightly_runs = [{**ci_run(2, "success", 0), "completed_at": iso(world.now)}, ci_run(1, "success", 90)]
    out = await world.run(5)
    assert world.ntfy.sent[-1][0] == "Back to normal: CI on main is green." and "back to normal: main_red" in out
    assert TOPIC not in out


async def test_a_red_nightly_run_is_pushed_while_pushes_stay_green_until_a_green_night(world):
    world.gitea.prs = []
    world.gitea.nightly_runs = [ci_run(2, "failure", 31, event="schedule"),
                                ci_run(1, "success", 1500, event="schedule")]
    out = await world.run()
    assert "main_red" in out and world.ntfy.sent[0][0] == "CI on main has been red for 31 minutes."
    world.gitea.main_runs = [ci_run(3, "success", 0, event="push")]  # an old push run: never read (#2372)
    await world.run(5)
    assert "main_red" in world.saved()["problems"] and len(world.ntfy.sent) == 1
    world.gitea.nightly_runs = [ci_run(4, "success", 0, event="schedule"), ci_run(2, "failure", 31, event="schedule")]
    await world.run(5)
    assert world.ntfy.sent[-1][0] == "Back to normal: CI on main is green."


async def test_main_ci_that_cant_be_read_says_unknown_and_never_clears(world):
    world.gitea.nightly_runs = [ci_run(2, "failure", 31)]
    await world.run()
    world.gitea.nightly_runs = GiteaError(403)
    out = await world.run(5)
    assert "main ci: unknown" in out and len(world.ntfy.sent) == 1  # no "back to normal"
    assert "main_red" in world.saved()["problems"]


async def test_main_red_says_nothing_while_gitea_is_down(world):
    world.gitea.nightly_runs = [ci_run(2, "failure", 120)]
    world.up = False
    out = await world.run()
    assert "main_red" not in out and world.ntfy.sent == [] and world.gitea.calls == []


async def test_reviews_paused_for_an_hour_is_pushed_then_back_to_normal(world):
    desk(world, (3, 10, SKIPPED), (2, 40, SKIPPED), (1, 65, SKIPPED))
    out = await world.run()
    assert "reviews_paused" in out
    assert world.ntfy.sent == [("The review desk has reviewed nothing for 65 minutes while PRs wait.",
                                Urgency.NORMAL)]
    desk(world, (4, 0, REVIEWED), (3, 10, SKIPPED))
    await world.run(5)
    assert world.ntfy.sent[-1][0] == "Back to normal: the review desk is reviewing again."


async def test_the_desk_is_read_newest_first_a_few_at_a_time_and_stops_at_a_review(world):
    desk(world, (7, 1, REVIEWED), *((i, 70 - 10 * i, SKIPPED) for i in range(1, 7)))
    await world.run()
    read = sorted(p for _, p in world.gitea.calls if p.startswith("/actions/runs/"))
    assert read == [f"/actions/runs/{i}/jobs" for i in (3, 4, 5, 6, 7)]  # one batch of five; 1 and 2 never read
    assert world.ntfy.sent == []


async def test_the_desk_reads_stop_once_a_run_is_an_hour_old(world):
    desk(world, *((i, 140 - 10 * i, SKIPPED) for i in range(1, 14)))  # 13 runs, 10 to 130 minutes old
    await world.run()
    read = {p for _, p in world.gitea.calls if p.startswith("/actions/runs/")}
    assert read == {f"/actions/runs/{i}/jobs" for i in range(4, 14)}  # two batches: the second reaches 60+ minutes
    assert world.ntfy.sent[0][0].startswith("The review desk has reviewed nothing for 100 minutes")


async def test_reviews_skipped_in_quiet_hours_are_not_a_stall(world):
    world.gitea.quiet = QUIET
    desk(world, (3, 10, SKIPPED), (2, 40, SKIPPED), (1, 65, SKIPPED))
    out = await world.run()
    assert "reviews_paused" not in out and world.ntfy.sent == []


@pytest.mark.parametrize("quiet", [GiteaError(403), GiteaError(404)])  # unreadable, or not set: the default is quiet
async def test_quiet_hours_unread_or_default_keep_it_quiet(world, quiet):
    world.gitea.quiet = quiet
    desk(world, (3, 10, SKIPPED), (2, 40, SKIPPED), (1, 65, SKIPPED))
    await world.run()
    assert world.ntfy.sent == []


async def test_a_job_list_that_cant_be_read_is_unknown_not_a_stall(world):
    desk(world, (3, 10, GiteaError(500)), (2, 40, SKIPPED), (1, 65, SKIPPED))
    await world.run()
    assert world.ntfy.sent == []


async def test_a_real_pause_is_told_as_the_pause_only(world):
    world.gitea.paused = 1
    desk(world, (3, 10, SKIPPED), (2, 40, SKIPPED), (1, 65, SKIPPED))
    out = await world.run()
    assert "office_paused" in out and "reviews_paused" not in out


@pytest.mark.parametrize("mode, told", [("all", True), ("urgent", False), ("off", False)])
async def test_voice_modes_apply_to_both(world, mode, told):
    world.alerts(mode, last_ok_minutes=1)
    world.gitea.nightly_runs = [ci_run(2, "failure", 40)]
    desk(world, (3, 10, SKIPPED), (2, 40, SKIPPED), (1, 65, SKIPPED))
    out = await world.run()
    assert ("main_red" in out and "reviews_paused" in out) is told
    assert bool(world.ntfy.sent) is told


async def test_a_re_run_of_the_red_run_is_no_back_to_normal(world):
    world.gitea.prs = []
    world.gitea.nightly_runs = [ci_run(101, "failure", 31), ci_run(100, "success", 90)]
    await world.run()
    world.gitea.nightly_runs = [{**ci_run(101, "", 0), "completed_at": None}, ci_run(100, "success", 95)]
    out = await world.run(5)
    assert "main ci: unknown" in out and len(world.ntfy.sent) == 1  # no "back to normal" while it runs
    assert "main_red" in world.saved()["problems"]


async def test_a_desk_run_still_in_flight_is_left_out_not_unknown(world):
    waiting = [{**j, "status": "waiting", "conclusion": ""} for j in SKIPPED]
    desk(world, (4, 1, waiting, ""), (3, 10, SKIPPED), (2, 40, SKIPPED), (1, 65, SKIPPED))
    out = await world.run()
    assert "reviews_paused" in out
    assert world.ntfy.sent[0][0].startswith("The review desk has reviewed nothing for 65 minutes")


async def test_a_desk_run_in_flight_whose_jobs_cant_be_read_is_unknown_not_left_out(world):
    desk(world, (4, 1, GiteaError(500), ""), (3, 10, SKIPPED), (2, 40, SKIPPED), (1, 65, SKIPPED))
    out = await world.run()
    assert "review desk: unknown" in out and world.ntfy.sent == []


async def test_the_desk_reads_keep_when_each_scope_decided(world):
    decided = [{**SCOPE_OK, "completed_at": iso(world.now - timedelta(minutes=58))}, *SKIPPED[1:]]
    desk(world, (1, 60, decided))
    found = await read_review_runs(ReadOnlyGitea(world.gitea), world.now)
    assert found == (ReviewRun(ago(60), False, ago(58)),)


async def test_more_no_review_runs_than_it_reads_in_an_hour_is_unknown_not_fine(world):
    desk(world, *((i, 26 - i, SKIPPED) for i in range(1, 26)))  # 25 runs, 1 to 25 minutes old
    out = await world.run()
    assert "review desk: unknown" in out and world.ntfy.sent == []
    assert len({p for _, p in world.gitea.calls if p.startswith("/actions/runs/")}) == 20


async def test_a_young_streak_with_every_run_read_is_fine(world):
    desk(world, *((i, 21 - i, SKIPPED) for i in range(1, 21)))  # 20 runs, all read, none an hour old
    out = await world.run()
    assert "review desk: unknown" not in out and "reviews_paused" not in out

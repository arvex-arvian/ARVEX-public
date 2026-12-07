"""Starve guard (#2277): one push when too little can start, usage is flat while slots sit idle, or tickets sit in
review with no PR. Gitea and ntfy are fakes and the clock is passed in: nothing here sleeps or talks to a service."""

import datetime as dt
import json
import pathlib
import sys
import time

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE))
sys.path.insert(0, str(OFFICE.parent))

import starve_counts as sc  # noqa: E402
import starve_guard as sg  # noqa: E402

_BASE = 1_800_000_000.0
NOON = _BASE - (time.localtime(_BASE).tm_hour - 12) * 3600  # noon on the PC clock, in any timezone
H = 3600


def iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec="seconds")


def ticket(n, *labels, milestone=True):
    return {"number": n, "title": f"secret title {n}", "labels": [{"name": x} for x in labels],
            "milestone": {"title": "M1"} if milestone else None}


def usage_comment(rows, cid=55):
    state = {"week_end": "x", "readings": rows}
    return {"id": cid, "user": {"login": "gitea-actions"},
            "body": f"{sg.MARKER}\n### Usage watch\n<!-- usage-watch-state: {json.dumps(state)} -->"}


class Office:
    """A fake Gitea and round state. `fail` holds path prefixes whose reads raise."""

    def __init__(self, tmp_path, now=NOON):
        self.now = now
        self.queue = [ticket(n) for n in range(100, 110)]  # 10 startable
        self.prs, self.runs, self.fail, self.calls, self.pushes, self.logs = [], [], set(), [], [], []
        self.rows = []
        self.state = {}
        self.path = tmp_path / "starve_guard_state.json"
        self.idle(free=0)

    def idle(self, free=2, waiting=0, paused="", at=None):
        self.state["fresh_rounds"] = {"now": {"at": self.now if at is None else at, "free": free, "waiting": waiting,
                                              "paused": paused, "started": 0, "open": 3}}

    def flat_usage(self, pct=3.0):
        self.rows = [[iso(self.now - 2 * H - 600), pct, "plan"], [iso(self.now - H), pct, "plan"],
                     [iso(self.now - 600), pct, "plan"]]

    def call(self, method, path, body=None):
        self.calls.append(path)
        if any(path.startswith(f) for f in self.fail):
            raise OSError("gitea down")
        if path.startswith("/issues?state=open&type=issues&labels=office-queue"):
            return self.queue if "page=1" in path else []
        if path.startswith("/pulls"):
            return self.prs
        if path.startswith("/actions/tasks"):
            return {"workflow_runs": self.runs}
        if path.startswith("/issues?state=open&type=issues&labels=office-ops"):
            return [{"number": 1}]
        if path.startswith("/issues/1/comments") or path == "/issues/comments/55":
            c = usage_comment(self.rows)
            return [c] if path.startswith("/issues/1/") else c
        raise AssertionError(path)

    def push(self, title, msg):
        self.pushes.append((title, msg))

    def round(self, after=0):
        self.now += after
        if self.state.get("fresh_rounds"):
            self.state["fresh_rounds"]["now"]["at"] = self.now
        return sg.check(self.call, self.logs.append, self.state, self.push, now=self.now, path=self.path)


@pytest.fixture
def office(tmp_path):
    return Office(tmp_path)


# ------------------------------------------------------------------ counts


def test_counts_and_cause_line_use_idle_guards_rule():
    queue = [ticket(1), ticket(2, "blocked"), ticket(3, "in-review"), ticket(4, "in-progress"),
             ticket(5, milestone=False), ticket(6, "in-review"), ticket(1280)]  # 1280 is in idle_guard's KEEP
    c = sc.counts(queue, [{"body": "Part of #6"}])
    assert c == {"startable": 1, "held": 2, "review_no_pr": 2, "no_milestone": 1}
    assert sc.cause_line(c) == "1 startable: 2 held, 2 in review with no PR, 1 with no milestone"


def test_tickets_the_manager_never_starts_are_held_not_startable():
    queue = [ticket(1, "office-failed", "office-retried"), ticket(2, "epic"), ticket(3, "wontfix"),
             ticket(4, "kit-built"), ticket(5, "office"), ticket(6, "office-failed"), ticket(7),
             {**ticket(8), "body": "**Depends on:** #7"}, {**ticket(9), "body": "**Depends on:** #500"}]
    assert sc.counts(queue, []) == {"startable": 3, "held": 6, "review_no_pr": 0, "no_milestone": 0}  # 6, 7, 9


def test_the_manager_rule_copies_match_office_model():
    from scripts.office.model import _DEPENDS, HOLD_LABELS

    assert sc.HOLD_LABELS_COPY == HOLD_LABELS
    assert (sc.DEPENDS.pattern, sc.DEPENDS.flags) == (_DEPENDS.pattern, _DEPENDS.flags)


def test_flat_needs_a_fresh_plan_reading_and_one_2_hours_older():
    now = NOON
    assert sc.flat([[iso(now - 2 * H - 600), 3.0, "plan"], [iso(now - 600), 3.0, "plan"]], now) is True
    assert sc.flat([[iso(now - 2 * H - 600), 3.0, "plan"], [iso(now - 600), 3.5, "plan"]], now) is False
    assert sc.flat([[iso(now - 2 * H - 599), 3.0, "plan"], [iso(now - 600), 3.0, "plan"]], now) is None  # 1 s short
    assert sc.flat([[iso(now - H), 3.0, "plan"], [iso(now - 600), 3.0, "plan"]], now) is None  # under 2 h apart
    assert sc.flat([[iso(now - 4 * H), 3.0, "plan"], [iso(now - 2 * H), 3.0, "plan"]], now) is None  # newest stale
    assert sc.flat([[iso(now - 4 * H), 3.0, "plan"], [iso(now - 95 * 60), 3.0, "plan"]], now) is True  # a late run
    assert sc.flat([[iso(now - 3 * H), 3.0, "estimate"], [iso(now - 600), 3.0, "estimate"]], now) is None
    assert sc.flat(None, now) is None


def test_the_usage_comment_pattern_matches_the_usage_watchs_own():
    import usage_watch_state

    assert sc.USAGE_STATE.pattern == usage_watch_state._STATE.pattern


# ------------------------------------------------------------------ (a) low queue


def test_low_queue_pushes_on_the_second_round_with_the_cause(office):
    office.queue = [ticket(1), ticket(2), ticket(3, "blocked"), ticket(4, "in-review"), ticket(5, milestone=False)]
    assert office.round() == []  # one round may be a top-up mid-way
    assert office.round(600) == ["low"]
    title, msg = office.pushes[0]
    assert title == "ARVEX office is starving"
    assert "2 startable: 1 held, 1 in review with no PR, 1 with no milestone" in msg
    assert json.loads(office.path.read_text(encoding="utf-8"))["ready"] == {"n": 2, "at": office.now}  # #1594


def test_an_unreadable_queue_keeps_the_last_ready_count_with_its_time(office):
    office.round()
    office.fail.add("/issues?state=open&type=issues&labels=office-queue")
    office.round(600)
    assert json.loads(office.path.read_text(encoding="utf-8"))["ready"] == {"n": 10, "at": office.now - 600}


def test_a_full_queue_pushes_nothing_and_resets_the_streak(office):
    office.queue = [ticket(1)]
    office.round()
    office.queue = [ticket(n) for n in range(10)]
    office.round(600)
    office.queue = [ticket(1)]
    assert office.round(600) == []
    assert office.pushes == []


# ------------------------------------------------------------------ (b) flat usage


def test_flat_usage_with_idle_slots_pushes(office):
    office.flat_usage(3.0)
    office.idle(free=3)
    assert office.round() == ["flat"]
    msg = office.pushes[0][1]
    assert msg.startswith("Usage flat at 3% for 2 h, 3 slots idle. 10 startable: 0 held")


@pytest.mark.parametrize("kw", [{"paused": "autopilot is off"}, {"paused": "the office-paused ticket is open"},
                                {"free": 0}, {"waiting": 2}])
def test_no_flat_push_while_paused_busy_or_full(office, kw):
    office.flat_usage()
    office.idle(**{"free": 3, **kw})
    assert office.round() == []
    assert office.pushes == []


def test_no_flat_push_while_usage_rises(office):
    office.flat_usage()
    office.rows[-1][1] = 4.0
    office.idle(free=3)
    assert office.round() == []


def test_an_idle_guard_push_in_the_last_3_hours_keeps_flat_quiet(office):
    office.flat_usage()
    office.idle(free=3)
    office.state["idle_guard"] = {"pushed": office.now - 2 * H}
    assert office.round() == []
    office.state["idle_guard"] = {"pushed": office.now - 3 * H - 1}
    office.rows = []  # the cached reading is used: no new read within 30 minutes
    assert office.round(1) == ["flat"]


def test_estimate_only_readings_are_unknown_with_one_log_line(office):
    office.rows = [[iso(office.now - 3 * H), 3.0, "estimate"], [iso(office.now - 600), 3.0, "estimate"]]
    office.idle(free=3)
    assert office.round() == []
    assert office.round(31 * 60) == []
    assert [line for line in office.logs if "flat unknown" in line] == [
        "starve guard: flat unknown (no fresh plan readings 2 h apart)"]


def test_a_stale_slot_reading_is_unknown(office):
    office.flat_usage()
    office.idle(free=3, at=office.now - 21 * 60)
    assert sg.check(office.call, office.logs.append, office.state, office.push, now=office.now,
                    path=office.path) == []
    assert "starve guard: flat unknown (no slot reading)" in office.logs


def test_unreadable_usage_is_unknown_never_zero(office):
    office.flat_usage()
    office.idle(free=3)
    office.fail = {"/issues?state=open&type=issues&labels=office-ops"}
    assert office.round() == []
    assert office.round(31 * 60) == [] and office.round(10 * 60) == []  # a second failed read, then the cache
    assert [line for line in office.logs if "starve guard: flat" in line or "usage" in line] == [
        "starve guard: flat unknown (usage read failed: OSError)"]


def test_the_usage_comment_is_read_once_per_30_minutes_then_by_its_id(office):
    office.flat_usage()
    office.round()
    assert sum("/comments" in c for c in office.calls) == 1
    office.round(10 * 60)
    assert sum("/comments" in c for c in office.calls) == 1  # cached
    office.round(30 * 60)
    assert office.calls.count("/issues/comments/55") == 1  # straight to the comment, no issue list


# ------------------------------------------------------------------ (c) stuck labels


def test_stuck_in_review_with_no_pr_or_job_pushes_after_an_hour(office):
    office.queue = [ticket(n) for n in range(10)] + [ticket(7001, "in-review"), ticket(7002, "in-progress"),
                                                     ticket(7003, "in-review"), ticket(7004, "in-progress")]
    office.prs = [{"body": "Closes #7003"}]
    office.runs = [{"display_title": "Office #7004", "status": "running"},
                   {"display_title": "Office #7001", "status": "success"}]
    assert office.round() == []
    assert office.round(H) == []  # exactly one hour: not yet over it
    assert office.round(600) == ["stuck"]
    assert office.pushes[0][1] == "In review or in progress over 1 h with no PR and no job: #7001, #7002."


def test_a_ticket_that_leaves_the_stuck_state_starts_its_hour_again(office):
    office.queue = [ticket(n) for n in range(10)] + [ticket(7001, "in-review")]
    office.round()
    office.prs = [{"body": "Part of #7001"}]
    office.round(50 * 60)
    office.prs = []
    assert office.round(20 * 60) == []  # 70 minutes since first seen, but only 0 since it was stuck again


def test_more_than_10_stuck_tickets_are_cut_with_a_count(office):
    office.queue = [ticket(n) for n in range(10)] + [ticket(8000 + n, "in-progress") for n in range(13)]
    office.round()
    assert office.round(H + 60) == ["stuck"]
    msg = office.pushes[0][1]
    assert "#8009." not in msg and msg.endswith("#8009 +3 more.")


def test_jobs_waiting_for_a_runner_hold_the_stuck_hour_back(office):
    office.queue = [ticket(n) for n in range(10)] + [ticket(7001, "in-progress")]
    office.idle(free=0, waiting=2)  # its run may be one of them: no task exists until a runner takes it
    office.round()
    assert office.round(2 * H) == []
    assert "starve guard: stuck unknown (jobs waiting for a runner)" in office.logs
    office.idle(free=1)
    assert office.round() == []  # nothing waits now: the hour starts here
    assert office.round(H + 60) == ["stuck"]


def test_unreadable_jobs_leave_stuck_unknown(office):
    office.queue = [ticket(n) for n in range(10)] + [ticket(7001, "in-review")]
    office.round()
    office.fail = {"/actions/tasks"}
    assert office.round(2 * H) == []
    assert "starve guard: stuck unknown (jobs unreadable: OSError)" in office.logs


# ------------------------------------------------------------------ repeat, quiet hours, unknown, one push


def test_each_check_repeats_at_most_every_3_hours(office):
    office.queue = [ticket(1)]
    office.round()
    assert office.round(600) == ["low"]
    assert office.round(2 * H) == []
    assert office.round(H - 600) == []
    assert office.round(600) == ["low"]
    assert len(office.pushes) == 2


def test_all_due_checks_go_out_as_one_push(office):
    office.queue = [ticket(1), ticket(7001, "in-review")]
    office.round()  # slots full: only the low streak and the stuck clock start
    office.now += H + 60
    office.flat_usage()
    office.idle(free=1)
    assert office.round() == ["low", "flat", "stuck"]
    assert len(office.pushes) == 1
    msg = office.pushes[0][1]
    assert msg.startswith("Few tickets can start. 1 startable:") and "Usage flat at 3%" in msg and "#7001." in msg


def test_quiet_hours_hold_the_push_till_7am_if_the_problem_lasts(tmp_path):
    office = Office(tmp_path, now=NOON + 11 * H)  # 11pm
    office.queue = [ticket(1)]
    office.round()
    assert office.round(600) == []
    assert office.round(7 * H) == []  # 6:10am
    assert office.round(50 * 60) == ["low"]  # 7:00am, still low


def test_a_problem_gone_by_7am_is_never_pushed(tmp_path):
    office = Office(tmp_path, now=NOON + 13 * H)  # 1am
    office.queue = [ticket(1)]
    office.round()
    office.round(600)
    office.queue = [ticket(n) for n in range(10)]
    assert office.round(6 * H) == []  # 7:10am
    assert office.pushes == []


def test_an_unreadable_queue_is_unknown_never_zero(office):
    office.fail = {"/issues?state=open&type=issues&labels=office-queue"}
    assert office.round() == [] and office.round(600) == []
    assert office.pushes == []
    assert [line for line in office.logs if "low unknown" in line] == [
        "starve guard: low unknown (queue unreadable: OSError)"]


def test_an_unreadable_queue_between_two_low_rounds_breaks_the_streak(office):
    office.queue = [ticket(1)]
    office.round()
    office.fail = {"/issues?state=open&type=issues&labels=office-queue"}
    office.round(600)
    office.fail = set()
    assert office.round(600) == []
    assert office.round(600) == ["low"]


def test_a_failed_push_is_tried_again_next_round(office):
    office.queue = [ticket(1)]
    office.push = lambda title, msg: False
    office.round()
    assert office.round(600) == []
    office.push = lambda title, msg: office.pushes.append(msg)
    assert office.round(600) == ["low"]


# ------------------------------------------------------------------ state file


def test_state_holds_only_numbers_and_times_and_the_push_no_ticket_text(office):
    office.queue = [ticket(1), ticket(7001, "in-review")]
    office.flat_usage()
    office.round()
    office.round(H + 60)
    saved = office.path.read_text(encoding="utf-8")
    assert office.pushes and "secret" not in saved and "secret" not in json.dumps(office.pushes)
    assert set(json.loads(saved)["first_seen"]) == {"7001"}


def test_a_corrupt_state_file_starts_from_its_bak(office):
    office.queue = [ticket(1)]
    office.round()  # streak 1, saved with a .bak
    office.path.write_text("{cut off", encoding="utf-8")
    assert office.round(600) == ["low"]  # the .bak kept the streak
    assert any("unreadable" in line and ".bak" in line for line in office.logs)


def test_a_wrong_shaped_state_never_stops_the_guard(office):
    office.path.write_text(json.dumps({"told": [], "first_seen": "x", "low_rounds": "2"}), encoding="utf-8")
    office.queue = [ticket(1)]
    assert office.round() == []


@pytest.mark.parametrize("bad", [{"told": {"low": "x"}}, {"first_seen": {"7001": None}},
                                 {"usage": {"read_at": "x"}}, {"usage": {"read_at": 1, "rows": "x"}}])
def test_wrong_shaped_fields_inside_the_state_never_stop_the_guard(office, bad):
    office.path.write_text(json.dumps({"low_rounds": 1, **bad}), encoding="utf-8")
    office.queue = [ticket(1), ticket(7001, "in-review")]
    office.flat_usage()
    assert office.round() == ["low"]


def test_registered_right_after_the_idle_guard():
    text = (OFFICE / "lead_guards.py").read_text(encoding="utf-8")
    assert text.index('guard("idle guard"') < text.index('guard("starve guard"') < text.index('guard("ci retry"')

"""Stuck alert (#2353): a stall's cause with counts once per stall, and a queue-low push while a slot sits free.
Gitea and ntfy are fakes and the clock is passed in: nothing here sleeps or talks to a service."""

import datetime as dt
import pathlib
import sys
import time

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE))
sys.path.insert(0, str(OFFICE.parent))

import stall_rules as sr  # noqa: E402
import stuck_alert as sa  # noqa: E402

M = 60


def local(hour, minute=0):
    return time.mktime((2026, 12, 3, hour, minute, 0, 0, 0, -1))  # PC clock, in any timezone


def iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat(timespec="seconds")


def ticket(n, *labels):
    return {"number": n, "title": f"secret title {n}", "labels": [{"name": x} for x in labels],
            "milestone": {"title": "M1"}}


def pr(n, *labels):
    return {"number": n, "body": "", "labels": [{"name": x} for x in labels]}


class Office:
    """The Delivery Lead's round state, a fake Gitea queue and the pushes. Starts at 3:29am, the last merge."""

    def __init__(self, tmp_path, now=None, merged=None):
        self.now = local(3, 29) if now is None else now
        self.state = {"audited_until": iso(self.now if merged is None else merged)}
        self.queue, self.fail, self.pushes, self.logs = [], False, [], []
        self.prs = [pr(n, "changes-requested", "waiting-on-dilshan") for n in range(1, 7)]  # 6 parked
        self.path = tmp_path / "stuck_alert_state.json"
        self.mode, self.push_ok, self.audit_runs = "all", True, True
        self.slots(free=0)

    def slots(self, free=2, waiting=0, paused="", started=0):
        self.state["fresh_rounds"] = {"now": {"at": self.now, "free": free, "waiting": waiting, "paused": paused,
                                              "started": started}}

    def call(self, method, path, body=None):
        if self.fail:
            raise OSError("gitea down")
        assert path.startswith("/issues?state=open&type=issues&labels=office-queue"), path
        return self.queue if "page=1" in path else []

    def push(self, title, msg):
        if not self.push_ok:
            return False
        self.pushes.append((title, msg))
        return True

    def round(self, after=0):
        self.now += after
        if "fresh_rounds" in self.state:
            self.state["fresh_rounds"]["now"]["at"] = self.now
        if self.audit_runs:
            self.state["audited_at"] = self.now  # the merge audit finished earlier in this round
        return sa.check(self.call, self.push, self.logs.append, self.state, self.prs, now=self.now, path=self.path,
                        mode=self.mode)


def test_the_cause_comes_once_15_minutes_after_stuck_and_names_the_counts(tmp_path):
    o = Office(tmp_path)
    assert o.round(44 * M) == []  # not stuck yet
    assert o.round(15 * M) == []  # 59 minutes: "stuck" was 14 minutes ago
    assert o.round(1 * M) == ["cause"]  # 60 minutes
    title, msg = o.pushes[0]
    assert title == "ARVEX office: why nothing merges"
    assert "6 PRs sent back, 6 of them parked waiting on you" in msg and "0 tickets ready to build" in msg
    assert "no buildable work" in msg and "secret title" not in msg
    assert o.round(10 * M) == [] and o.round(60 * M) == []  # the same stall: said once
    assert len(o.pushes) == 1


def test_a_new_merge_ends_the_stall_and_the_next_stall_is_told_again(tmp_path):
    o = Office(tmp_path, now=local(12))
    o.round(60 * M)
    o.state["audited_until"] = iso(o.now)  # something merged
    assert o.round(10 * M) == []
    assert o.round(50 * M) == ["cause"] and len(o.pushes) == 2


def test_a_merge_audit_that_stopped_running_is_unknown_not_a_stall(tmp_path):
    # #2355 review: Gitea slow, the audit skipped on the round budget, PRs still merging: no "why nothing merges"
    o = Office(tmp_path, now=local(12))
    o.round(10 * M)
    o.audit_runs = False
    assert o.round(19 * M) == []  # audited 19 minutes ago: still counts, and not stuck yet
    assert o.round(51 * M) == [] and o.pushes == []  # last merge 80 min ago, but the audit last ran 70 min ago
    o.audit_runs = True
    assert o.round(10 * M) == ["cause"]  # it ran again and saw no merge: a real stall


def test_a_stall_told_before_the_audit_stopped_is_not_told_again(tmp_path):
    o = Office(tmp_path, now=local(12))
    assert o.round(60 * M) == ["cause"]
    o.audit_runs = False
    assert o.round(30 * M) == []  # unknown: the told stall is kept
    o.audit_runs = True
    assert o.round(10 * M) == [] and len(o.pushes) == 1


def test_a_new_stall_after_a_gap_with_no_rounds_is_told(tmp_path):
    # the PC slept: no round saw the merge end the first stall, the next round already sees a second one
    o = Office(tmp_path, now=local(12))
    assert o.round(60 * M) == ["cause"]
    o.state["audited_until"] = iso(o.now + 30 * M)
    assert o.round(120 * M) == ["cause"] and len(o.pushes) == 2


def test_no_open_pr_is_no_stall_and_no_merge_time_is_unknown(tmp_path):
    o = Office(tmp_path, now=local(12))
    o.prs = []
    assert o.round(90 * M) == []
    o = Office(tmp_path / "b", now=local(12))
    (tmp_path / "b").mkdir()
    del o.state["audited_until"]
    assert o.round(90 * M) == [] and o.pushes == []


def test_an_unreadable_queue_is_unknown_never_zero(tmp_path):
    o = Office(tmp_path, now=local(12))
    o.fail = True
    assert o.round(60 * M) == ["cause"]
    assert "unknown tickets ready to build" in o.pushes[0][1] and "no buildable work" not in o.pushes[0][1]
    assert any("queue unreadable (OSError)" in line for line in o.logs)


def queue_low(tmp_path, ready, free_minutes):
    o = Office(tmp_path, now=local(12))
    o.state["audited_until"] = iso(o.now + 10 * 3600)  # merges flow: only the queue is judged
    o.queue = [ticket(100 + n) for n in range(ready)]
    o.slots(free=2)
    o.round()
    return o, o.round(free_minutes * M)


def test_two_ready_and_a_slot_free_31_minutes_pushes_queue_low(tmp_path):
    o, sent = queue_low(tmp_path, 2, 31)
    assert sent == ["queue_low"]
    title, msg = o.pushes[0]
    assert title == "ARVEX office: queue low on buildable work"
    assert "Only 2 tickets" in msg and "free for 31 minutes" in msg and "6 sent-back PRs parked" in msg
    assert "Product manager" in msg
    assert o.round(10 * M) == []  # once per episode


def test_three_ready_or_a_slot_free_29_minutes_stays_quiet(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    assert queue_low(tmp_path / "a", 3, 40)[1] == []
    assert queue_low(tmp_path / "b", 2, 29)[1] == []


def test_a_busy_slot_ends_the_episode_and_restarts_the_clock(tmp_path):
    o, _ = queue_low(tmp_path, 2, 31)
    o.slots(free=0)
    o.round(10 * M)
    o.slots(free=1)
    assert o.round(10 * M) == []  # free again for 0 minutes
    assert o.round(30 * M) == ["queue_low"] and len(o.pushes) == 2


def test_a_reading_cut_short_by_the_round_budget_neither_starts_nor_stops_the_clock(tmp_path):
    o, _ = queue_low(tmp_path, 2, 10)
    o.slots(free=0, paused="round budget")
    o.round(10 * M)
    o.slots(free=2)
    assert o.round(11 * M) == ["queue_low"]


def test_a_night_push_is_repeated_once_at_7am_if_still_open(tmp_path):
    o = Office(tmp_path)  # 3:29am
    assert o.round(60 * M) == ["cause"]  # 4:29am
    assert o.round(120 * M) == []  # 6:29am: still night
    assert o.round(40 * M) == ["cause"]  # 7:09am
    assert o.round(60 * M) == [] and len(o.pushes) == 2


def test_a_night_alert_that_cleared_before_7am_is_not_repeated(tmp_path):
    o = Office(tmp_path)
    o.round(60 * M)
    o.state["audited_until"] = iso(o.now + 30 * M)  # merged at 4:59am
    o.round(60 * M)  # 5:29am
    o.state["audited_until"] = iso(o.now + 90 * M)  # and again at 6:59am
    assert o.round(100 * M) == [] and len(o.pushes) == 1  # 7:09am


def test_office_alerts_off_silences_both_and_urgent_only_silences_queue_low(tmp_path):
    o = Office(tmp_path, now=local(12))
    o.mode = "off"
    assert o.round(60 * M) == [] and o.pushes == []
    assert any("not pushed, office alerts are off" in line for line in o.logs)
    (tmp_path / "b").mkdir()
    o, _ = queue_low(tmp_path / "b", 2, 10)
    o.mode = "urgent"
    assert o.round(25 * M) == [] and o.pushes == []


def test_a_failed_push_is_tried_again_next_round(tmp_path):
    o = Office(tmp_path, now=local(12))
    o.push_ok = False
    assert o.round(60 * M) == []
    o.push_ok = True
    assert o.round(10 * M) == ["cause"]


def test_the_stuck_time_is_the_office_alarms(tmp_path):
    from arvex.watch.office_checks_facts import MERGES_STOPPED_AFTER

    assert sr.STUCK_AFTER == MERGES_STOPPED_AFTER.total_seconds()


def test_the_alerts_switch_is_read_from_arvexs_file(tmp_path):
    f = tmp_path / "office_alerts.json"
    assert sr.alerts_mode(f) == "all"  # missing
    f.write_text('{"v": 1, "mode": "off", "problems": {}, "last_ok": null}', encoding="utf-8")
    assert sr.alerts_mode(f) == "off"
    f.write_text("not json", encoding="utf-8")
    assert sr.alerts_mode(f) == "all"
    f.write_text('["off"]', encoding="utf-8")
    assert sr.alerts_mode(f) == "all"

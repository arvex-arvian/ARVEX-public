"""Still-stuck digest (#1515): one push that repeats while the office is stuck. No network, no Gitea."""

import importlib.util
import pathlib
import time

import pytest

spec = importlib.util.spec_from_file_location(
    "digest_guard", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "digest_guard.py")
dg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dg)


@pytest.fixture(autouse=True)
def roomy_disk(monkeypatch):
    """The real disk must not decide these tests (on 11 Nov the office PC had 0.5 GB free)."""
    monkeypatch.setattr(dg, "free_gb", lambda drive="C:\\": 100.0)
    monkeypatch.setattr(dg, "DISK_GUARD_STATE", pathlib.Path("no-such-folder") / "disk_guard.json")
    monkeypatch.setattr(dg, "read_cut_off", lambda now, db_path=dg.DB: None)  # no Gitea database in these tests
    monkeypatch.setattr(dg, "read_last_audit", lambda call, now: "2026-11-11")  # a fresh audit; #1646 has its own tests

NOW = time.mktime((2026, 11, 11, 15, 0, 0, 0, 0, -1))  # 3pm local


def stamp(age):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - age))


def pr(n, label, age):
    return {"number": n, "labels": [{"name": label}], "updated_at": stamp(age)}


def ticket(n, author="arvex-bot", milestone=None, labels=("office-queue",), updated=""):
    return {"number": n, "user": {"login": author}, "labels": [{"name": x} for x in labels],
            "milestone": {"title": milestone} if milestone else None, "updated_at": updated}


def test_approved_prs_waiting_over_an_hour_and_stale_sent_back_prs_are_stuck():
    found = dg.pr_problems([pr(1, "ready-to-merge", 2 * 3600), pr(2, "ready-to-merge", 600),
                            pr(3, "changes-requested", 2 * 86400), pr(4, "changes-requested", 3600)], NOW)
    assert "1 approved" in found["approved"] and "1 sent-back" in found["sent_back"]


def test_the_11_nov_queue_a_robot_label_with_no_milestone_can_never_start():
    tickets = [ticket(1455), ticket(1496)]
    found = dg.queue_problems(tickets, {1455: "arvex-bot", 1496: "arvex-bot"}, "arvex-bot", {"Earning"}, "dilshan")
    assert "2 ticket(s) look queued" in found["never"] and "dry" in found


def test_a_robot_label_inside_its_milestone_or_the_owners_label_can_start():
    tickets = [ticket(1, milestone="Earning"), ticket(2), ticket(3, author="dilshan")]
    found = dg.queue_problems(tickets, {1: "arvex-bot", 2: "dilshan"}, "arvex-bot", {"Earning"}, "dilshan")
    assert found == {}


def test_a_robot_label_in_a_parked_milestone_is_parked_on_purpose_not_stuck():
    tickets = [ticket(1, milestone="v0.1.0"), ticket(2, milestone="Earning")]
    found = dg.queue_problems(tickets, {1: "arvex-bot", 2: "arvex-bot"}, "arvex-bot", {"Earning"}, "dilshan")
    assert found == {}


def test_held_tickets_are_neither_ready_nor_a_problem():
    found = dg.queue_problems([ticket(1, labels=("office-queue", "in-review"))], {}, "arvex-bot", set(), "dilshan")
    assert found == {"dry": "Nothing queued can start, so the office has no new work."}


def test_one_push_then_a_repeat_every_hour_and_one_all_clear_after_two_empty_rounds():
    state, found = {}, {"dry": "Nothing queued can start, so the office has no new work."}
    title, msg = dg.decide(found, state, NOW)
    assert title == "ARVEX office: 1 thing(s) stuck" and "no new work" in msg
    assert dg.decide(found, state, NOW + 1800) == (None, None)
    assert dg.decide(found, state, NOW + 3600)[0] == "ARVEX office: 1 thing(s) stuck"
    assert dg.decide({}, state, NOW + 4200) == (None, None)
    assert dg.decide({}, state, NOW + 4800)[0] == "ARVEX office: all clear"
    assert dg.decide({}, state, NOW + 5400) == (None, None)


def test_a_problem_that_flaps_for_one_round_is_one_push_not_three():
    state = {}
    assert dg.decide({"slow": "a"}, state, NOW)[0]
    assert dg.decide({}, state, NOW + 600) == (None, None)
    assert dg.decide({"slow": "a"}, state, NOW + 1200) == (None, None)
    assert dg.decide({}, state, NOW + 1800) == (None, None)


def test_the_all_clear_waits_for_morning():
    two_am = time.mktime((2026, 11, 12, 2, 0, 0, 0, 0, -1))
    state = {}
    assert dg.decide({"approved": "a"}, state, two_am)[0]
    assert dg.decide({}, state, two_am + 600) == (None, None)
    assert dg.decide({}, state, two_am + 1200) == (None, None)
    assert dg.decide({}, state, two_am + 5 * 3600)[0] == "ARVEX office: all clear"


def test_a_new_problem_pushes_at_once_and_repeats_wait_for_morning():
    two_am = time.mktime((2026, 11, 12, 2, 0, 0, 0, 0, -1))
    state = {}
    assert dg.decide({"dry": "a"}, state, two_am)[0]
    assert dg.decide({"dry": "a"}, state, two_am + 3 * 3600) == (None, None)
    title, _ = dg.decide({"dry": "a", "approved": "b"}, state, two_am + 3 * 3600 + 600)
    assert title == "ARVEX office: 2 thing(s) stuck"


def http_error(code):
    return dg.urllib.error.HTTPError("http://gitea/x", code, "error", {}, None)


class Queue:
    """A fake Gitea for the queue read: `tickets` are the office-queue tickets, robot-labelled."""

    def __init__(self, tickets, variable_error=None):
        self.tickets, self.variable_error, self.calls = tickets, variable_error, []

    def __call__(self, method, path, body=None):
        self.calls.append(path)
        if path.startswith("/actions/variables/"):
            if self.variable_error:
                raise http_error(self.variable_error)
            if path.endswith("/OFFICE_MILESTONES"):  # the one list (#1593); the old mirror is not read
                return {"data": "Earning"}
            raise http_error(404)  # not set
        if "office-paused" in path:
            return []
        if path.startswith("/issues?"):
            return self.tickets
        return [{"type": "label", "label": {"name": "office-queue"}, "user": {"login": "arvex-bot"}}]

    def timelines(self):
        return [p for p in self.calls if "/timeline" in p]


def test_check_reads_the_queue_every_round_but_each_timeline_once_and_flags_a_slow_round():
    gitea, pushed, state = Queue([ticket(1455, updated="a")]), [], {}
    found = dg.check(gitea, lambda t, m: pushed.append(m), lambda m: None, state, [], last_round_seconds=840, now=NOW)
    assert found == ["dry", "never", "slow"] and len(pushed) == 1 and "14 minutes" in pushed[0]
    dg.check(gitea, lambda t, m: pushed.append(m), lambda m: None, state, [], now=NOW + 600)
    assert len(gitea.timelines()) == 1 and len(pushed) == 1
    gitea.tickets = [ticket(1455, updated="b"), ticket(1456, updated="a")]  # 1455 changed, 1456 is new
    dg.check(gitea, lambda t, m: pushed.append(m), lambda m: None, state, [], now=NOW + 1200)
    assert len(gitea.timelines()) == 3
    gitea.tickets = [ticket(1456, updated="a")]
    dg.check(gitea, lambda t, m: pushed.append(m), lambda m: None, state, [], now=NOW + 1800)
    assert list(state["digest"]["queued_by"]) == ["1456"] and len(gitea.timelines()) == 3


def test_an_empty_queue_is_seen_in_the_next_round_not_an_hour_later():
    gitea, state = Queue([ticket(1, milestone="Earning")]), {}
    assert dg.check(gitea, lambda t, m: None, lambda m: None, state, [], now=NOW) == []
    gitea.tickets = []
    assert dg.check(gitea, lambda t, m: None, lambda m: None, state, [], now=NOW + 600) == ["dry"]


def test_a_failed_variable_read_keeps_the_last_answer_and_does_not_push():
    gitea, pushed, logged = Queue([ticket(1, milestone="Earning")]), [], []
    state = {}
    dg.check(gitea, lambda t, m: pushed.append(m), logged.append, state, [], now=NOW)
    gitea.variable_error = 500  # a 500 or a timeout is not "the variable is not set"
    assert dg.check(gitea, lambda t, m: pushed.append(m), logged.append, state, [], now=NOW + 600) == []
    assert pushed == [] and logged == ["digest: queue read skipped: HTTPError"]


def test_a_failed_queue_read_keeps_the_last_problems():
    def broken(method, path, body=None):
        if "office-paused" in path:
            return []
        raise TimeoutError

    state, logged = {"digest": {"queue": {"dry": "Nothing queued can start."}}}, []
    assert dg.check(broken, lambda t, m: None, logged.append, state, [], now=NOW) == ["dry"]
    assert logged[0] == "digest: queue read skipped: TimeoutError"


def test_an_office_paused_by_the_burn_guard_is_stuck_and_says_its_ticket():
    def call(method, path, body=None):
        if path.endswith("OFFICE_AUTOPILOT"):
            return {"data": "false"}
        return [{"number": 1600}] if "office-paused" in path else []

    state = {}
    found = dg.check(call, lambda t, m: None, lambda m: None, state, [], now=NOW)
    assert found == ["paused"] and "ticket 1600" in state["digest"]["found"]["paused"]


def test_an_office_switched_off_on_purpose_has_no_queue_problem():
    def call(method, path, body=None):
        return {"data": "false"} if path.endswith("OFFICE_AUTOPILOT") else []

    assert dg.read_queue(call) == {}


def test_a_filling_disk_is_stuck_and_an_almost_full_one_says_so():
    assert dg.disk_problem(40.0) is None and dg.disk_problem(None) is None
    assert "getting full: 9 GB" in dg.disk_problem(9.2)
    assert "almost full: 0.5 GB" in dg.disk_problem(0.5)

    def call(method, path, body=None):
        return []

    state = {"digest": {"queue_read": NOW}}
    assert "disk" in dg.check(call, lambda t, m: None, lambda m: None, state, [], now=NOW, free=0.5)
    assert "disk" not in dg.check(call, lambda t, m: None, lambda m: None, state, [], now=NOW + 600, free=60.0)


def test_with_arvexs_disk_guard_installed_the_digest_leaves_the_disk_to_it(tmp_path):
    state_file = tmp_path / "disk_guard.json"
    state_file.write_text('{"low": true}', encoding="utf-8")
    found = dg.check(lambda m, p, b=None: [], lambda t, m: None, lambda m: None, {"digest": {"queue_read": NOW}}, [],
                     now=NOW, free=0.5, disk_guard_state=state_file)
    assert "disk" not in found


def test_sent_back_prs_alone_repeat_once_a_day_not_every_hour():
    state, found = {}, {"sent_back": "5 sent-back PR(s) have had no change for a day."}
    assert dg.decide(found, state, NOW)[0]
    assert dg.decide(found, state, NOW + 3 * 3600) == (None, None)
    both = {**found, "approved": "1 approved PR(s) have waited over an hour to merge (7)."}
    assert dg.decide(both, state, NOW + 3 * 3600 + 600)[0]  # something urgent joins: said at once


def test_a_comment_on_a_stuck_pr_does_not_reset_its_clock():
    seen = {}
    approved = {"number": 7, "labels": [{"name": "ready-to-merge"}], "updated_at": stamp(600),
                "head": {"sha": "a" * 40}}
    assert dg.pr_problems([approved], NOW, seen) == {}  # 10 minutes: not stuck yet
    later = NOW + 2 * 3600
    commented = dict(approved, updated_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(later - 60)))
    assert "1 approved" in dg.pr_problems([commented], later, seen)["approved"]  # a comment a minute ago: no reset


def test_a_new_commit_or_a_merge_starts_the_clock_again_and_forgets_the_old_entry():
    seen = {}
    old = {"number": 7, "labels": [{"name": "changes-requested"}], "updated_at": stamp(2 * 86400),
           "head": {"sha": "a" * 40}}
    assert "1 sent-back" in dg.pr_problems([old], NOW, seen)["sent_back"]  # already old when first seen
    pushed = dict(old, updated_at=stamp(60), head={"sha": "b" * 40})
    assert dg.pr_problems([pushed], NOW, seen) == {} and list(seen) == ["7:changes-requested:" + "b" * 12]
    assert dg.pr_problems([], NOW, seen) == {} and seen == {}


def test_an_empty_queue_is_pushed_once_a_day_not_every_hour():
    """#2139 (#1763 review): "empty" waits for Dilshan to pick work, so it repeats daily, like sent-back PRs."""
    state, found = {}, {"empty": "The office queue is empty"}
    assert dg.decide(found, state, NOW)[0] == "ARVEX office: 1 thing(s) stuck"
    assert dg.decide(found, state, NOW + 2 * dg.REPEAT) == (None, None)
    assert dg.decide(found, state, NOW + dg.DAY - 60) == (None, None)
    assert dg.decide(found, state, NOW + dg.DAY)[0]
    mixed = {"empty": "e", "never": "n"}
    assert dg.decide(mixed, {"keys": ["empty", "never"], "told": NOW}, NOW + dg.REPEAT)[0]  # a real stuck: hourly

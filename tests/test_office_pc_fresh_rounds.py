"""Fresh rounds (#1659): idle slots while PRs are open start fix and conflict rounds by themselves.

Fake `call` and `git`, and a small copy of Gitea's tables. No network, no Gitea, no real git."""

import importlib.util
import pathlib
import sqlite3
import urllib.error
from datetime import datetime, timezone

import pytest

from scripts.office_manager import quiet_hours

spec = importlib.util.spec_from_file_location(
    "fresh_rounds", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "fresh_rounds.py")
fr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fr)
spec = importlib.util.spec_from_file_location(
    "digest_guard", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "digest_guard.py")
dg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dg)

NOW = 2_000_000_000
HOUR = 3600
CAPACITY = {"DILSHAN-2": 4}
AUTH = "Authorization: Basic c2VjcmV0"


def make_db(tmp_path, waiting=0, running=0, conflicts_at=None, name="gitea.db", now=NOW):
    path = tmp_path / name
    db = sqlite3.connect(path)
    db.execute("create table action_runner (id int, name text, is_disabled int, last_online int, deleted int)")
    db.execute("create table action_task (id integer primary key, runner_id int, status int)")
    db.execute("create table action_run_job (id integer primary key, status int)")
    db.execute("create table action_run (id integer primary key, workflow_id text, created int)")
    db.execute("insert into action_runner values (1, 'DILSHAN-2', 0, ?, 0)", (now - 30,))
    db.execute("insert into action_runner values (2, 'DILSHAN-3', 0, ?, 0)", (now - 3 * HOUR,))  # offline
    db.executemany("insert into action_run_job (status) values (?)", [(fr.WAITING,)] * waiting + [(1,)] * 5)
    db.executemany("insert into action_task (runner_id, status) values (1, ?)", [(fr.RUNNING,)] * running)
    db.execute("insert into action_run (workflow_id, created) values ('office-review-pr.yml', ?)", (NOW - 60,))
    if conflicts_at is not None:
        db.execute("insert into action_run (workflow_id, created) values (?, ?)", (fr.CONFLICTS, conflicts_at))
    db.commit()
    db.close()
    return f"file:{path}?mode=ro"


def pr(n, age_h, labels=("changes-requested",), ref=None, draft=False):
    return {"number": n, "labels": [{"name": x} for x in labels], "draft": draft,
            "head": {"sha": f"{n:040x}", "ref": ref or f"office/issue-{n}", "repo_id": 1, "age": age_h * HOUR},
            "base": {"ref": "main", "repo_id": 1}}


class FakeGit:
    def __init__(self, prs, refuse=()):
        self.times = {p["head"]["sha"]: NOW - p["head"]["age"] for p in prs}
        self.refuse = set(refuse)
        self.pushed = []

    def __call__(self, *args, cwd=None):
        if args[0] == "log":
            if args[-1] not in self.times:
                return 128, f"fatal: bad object {args[-1]}"
            return 0, str(self.times[args[-1]])
        if "commit-tree" in args:
            parent = args[args.index("-p") + 1]
            return 0, "f" * 39 + parent[-1]
        if args[0] == "push":
            sha, ref = args[2].split(":")
            if ref.removeprefix("refs/heads/") in self.refuse:
                return 1, "! [rejected] (non-fast-forward)"  # the real git() already hides the auth header
            self.pushed.append(ref.removeprefix("refs/heads/office/issue-"))
            return 0, ""
        raise AssertionError(args)


def stamp(at):
    return datetime.fromtimestamp(at, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def revise_mark(at, head="abc"):
    body = f"### revise\nThe approver asked for changes, so a developer is {fr.REVISE_MARK} now (head {head})."
    return {"body": body, "created_at": stamp(at)}


class FakeCall:
    """Gitea's API: the office is on and outside quiet hours unless a test says otherwise."""

    def __init__(self, variables=None, quiet_off=(), office_paused=False, comments=None, broken=()):
        self.posts = []
        self.vars = {"OFFICE_AUTOPILOT": "true", "OFFICE_QUIET_HOURS": "off"} if variables is None else variables
        self.quiet_off, self.office_paused = list(quiet_off), office_paused
        self.comments, self.broken = comments or {}, set(broken)

    def __call__(self, method, path, body=None):
        if method == "POST":
            self.posts.append((path, body))
            return None
        assert method == "GET"
        if path.startswith("/actions/variables/"):
            name = path.rsplit("/", 1)[1]
            if name not in self.vars:
                raise urllib.error.HTTPError(path, 404, "Not Found", None, None)
            return {"data": self.vars[name]}
        if "labels=office-quiet-off" in path:
            return self.quiet_off
        if "labels=office-paused" in path:
            return [{"number": 77}] if self.office_paused else []
        n = int(path.split("/")[2])
        if n in self.broken:
            raise urllib.error.URLError("timed out")
        assert "since=" in path
        return self.comments.get(n, [])


def run(tmp_path, prs, state=None, refuse=(), now=NOW, call=None, **db):
    git, call, lines = FakeGit(prs, refuse), call or FakeCall(), []
    state = {} if state is None else state
    done = fr.check(call, git, lines.append, state, prs, now, make_db(tmp_path, now=now, **db), CAPACITY)
    return done, git, call, lines, state


def test_zero_waiting_and_seven_eligible_prs_get_exactly_five_fresh_rounds_oldest_first(tmp_path):
    prs = [pr(10 + i, age) for i, age in enumerate([7, 30, 9, 50, 12, 8, 20])]
    done, git, call, lines, state = run(tmp_path, prs)
    assert done == [13, 11, 16, 14, 12]  # 50 h, 30 h, 20 h, 12 h, 9 h
    assert len(git.pushed) == 5
    assert state["fresh_rounds"]["counts"] == {"13": 1, "11": 1, "16": 1, "14": 1, "12": 1}
    assert len(lines) == 5 and all("fresh fix round" in line for line in lines)
    assert call.posts == []  # no conflicted PR open


class Budget:
    """The Delivery Lead's out_of_time (#1689): used up after `calls` checks."""

    def __init__(self, calls):
        self.left = calls

    def __call__(self):
        self.left -= 1
        return self.left < 0


def test_past_the_round_budget_no_git_work_starts_and_the_slot_reading_is_kept(tmp_path):
    prs = [pr(1, 30), pr(2, 30, labels=("changes-requested", "merge-conflict"))]
    git, call, lines = FakeGit(prs), FakeCall(), []
    state = {"fresh_rounds": {"counts": {"5": 4, "99": 4}, "now": {"needs_person": [5, 99]}}}  # 99 closed since
    done = fr.check(call, git, lines.append, state, prs + [pr(5, 40)], NOW, make_db(tmp_path), CAPACITY,
                    out_of_time=Budget(0))
    assert (done, git.pushed, call.posts) == ([], [], [])  # no empty commit, no office-conflicts start
    assert lines == ["fresh rounds skipped: round budget"]
    reading = state["fresh_rounds"]["now"]
    assert (reading["at"], reading["free"], reading["waiting"], reading["open"]) == (NOW, 4, 0, 3)
    assert reading["slots"] == 4  # every slot, for the daily summary's "busy of" (#1594)
    assert reading["needs_person"] == [5]  # not read again this round: last round's answer, without closed PRs
    assert set(dg.fresh_problems(state["fresh_rounds"], NOW)) == {"fresh_limit"}  # and no false "slots idle"


def test_the_budget_running_out_mid_round_stops_before_the_next_push(tmp_path):
    prs = [pr(1, 30), pr(2, 20), pr(3, 10), pr(4, 1, labels=("merge-conflict",))]
    git, call, lines = FakeGit(prs), FakeCall(), []
    state = {}
    # the first check, three head reads, the check after them and the first PR's check pass, then it is used up
    done = fr.check(call, git, lines.append, state, prs, NOW, make_db(tmp_path), CAPACITY, out_of_time=Budget(6))
    assert done == [1] and git.pushed == ["1"]
    assert lines[-1] == "fresh rounds skipped: round budget"
    assert call.posts == []  # office-conflicts waits for the next round too
    assert state["fresh_rounds"]["counts"] == {"1": 1}  # 2 and 3 are not counted: they get their round next time
    assert state["fresh_rounds"]["now"]["started"] == 1


def test_the_budget_running_out_while_reading_heads_starts_nothing(tmp_path):
    prs = [pr(1, 30), pr(2, 20)]
    git, call, lines = FakeGit(prs), FakeCall(), []
    state = {}
    done = fr.check(call, git, lines.append, state, prs, NOW, make_db(tmp_path), CAPACITY, out_of_time=Budget(2))
    assert (done, git.pushed) == ([], [])
    assert lines == ["fresh rounds skipped: round budget"]
    assert "idle" not in dg.fresh_problems(state["fresh_rounds"], NOW)


def test_the_budget_running_out_during_the_last_head_read_starts_no_gitea_call(tmp_path):
    prs = [pr(1, 30), pr(2, 1, labels=("merge-conflict",))]
    git, call, lines, gets = FakeGit(prs), FakeCall(), [], []

    def counted(method, path, body=None):
        gets.append(path)
        return call(method, path, body)

    # the first check and the head read's check pass; the head read itself uses up the budget
    done = fr.check(counted, git, lines.append, {}, prs, NOW, make_db(tmp_path), CAPACITY, out_of_time=Budget(2))
    assert (done, git.pushed, gets) == ([], [], [])  # no pause-switch reads, no comments read, no dispatch
    assert lines == ["fresh rounds skipped: round budget"]


def test_the_budget_running_out_with_no_pr_to_retry_holds_the_conflicts_dispatch_for_the_next_round(tmp_path):
    prs = [pr(1, 30), pr(2, 1, labels=("merge-conflict",))]
    git, call, lines = FakeGit(prs), FakeCall(), []
    state = {"fresh_rounds": {"counts": {"1": fr.MAX_FRESH}}}  # 1 is used up: the loop has nothing to do
    # the first check, the head read's check and the check after the head reads pass, then it is used up
    done = fr.check(call, git, lines.append, state, prs, NOW, make_db(tmp_path), CAPACITY, out_of_time=Budget(3))
    assert (done, call.posts) == ([], [])
    assert lines[-1] == "fresh rounds skipped: round budget"
    assert state["fresh_rounds"]["now"]["paused"] == "round budget"
    later = NOW + 600  # the next round is fast
    fr.check(call, git, lines.append, state, prs, later, make_db(tmp_path, name="next.db", now=later), CAPACITY)
    assert call.posts == [(f"/actions/workflows/{fr.CONFLICTS}/dispatches", {"ref": "main"})]


def test_ten_waiting_jobs_start_nothing(tmp_path):
    prs = [pr(1, 30), pr(2, 30, labels=("merge-conflict",))]
    done, git, call, lines, _ = run(tmp_path, prs, waiting=10)
    assert (done, git.pushed, call.posts, lines) == ([], [], [], [])


def test_three_waiting_jobs_are_already_enough(tmp_path):
    done, git, _, _, _ = run(tmp_path, [pr(1, 30)], waiting=3)
    assert done == [] and git.pushed == []


def test_all_slots_count_only_the_online_runners(tmp_path):
    db = make_db(tmp_path, running=3)  # DILSHAN-3 is offline: its 2 slots are neither busy nor free (#1594)
    assert fr.read_slots(NOW, {"DILSHAN-2": 4, "DILSHAN-3": 2}, db) == (0, 1, 0, 4)


def test_no_free_slot_starts_nothing(tmp_path):
    prs = [pr(1, 30), pr(2, 30, labels=("merge-conflict",))]
    done, git, call, _, state = run(tmp_path, prs, running=4)  # the online runner is full, the other is offline
    assert (done, git.pushed, call.posts) == ([], [], [])
    assert state["fresh_rounds"]["now"]["free"] == 0


def test_a_pr_at_four_fresh_rounds_is_skipped_and_named_in_the_digest(tmp_path):
    state = {"fresh_rounds": {"counts": {"5": 4}}}
    done, git, _, _, state = run(tmp_path, [pr(5, 40), pr(6, 10)], state)
    assert done == [6] and git.pushed == ["6"]
    assert state["fresh_rounds"]["counts"]["5"] == 4
    assert state["fresh_rounds"]["now"]["needs_person"] == [5]
    found = dg.fresh_problems(state["fresh_rounds"], NOW)
    assert found["fresh_limit"].startswith("Needs a person") and "(5)" in found["fresh_limit"]


def test_a_pr_changed_less_than_six_hours_ago_is_skipped(tmp_path):
    done, git, _, _, _ = run(tmp_path, [pr(1, 5.9), pr(2, 6)])
    assert done == [2] and git.pushed == ["2"]


def test_only_sent_back_office_prs_with_no_conflict_and_not_draft(tmp_path):
    prs = [pr(1, 30, labels=("ready-to-merge",)), pr(2, 30, labels=("changes-requested", "merge-conflict")),
           pr(3, 30, draft=True), pr(4, 30, ref="feature/x"), pr(5, 30)]
    fork = pr(6, 30)
    fork["head"]["repo_id"] = 9
    done, _, _, _, _ = run(tmp_path, prs + [fork])
    assert done == [5]


def test_a_refused_push_is_logged_and_not_counted(tmp_path):
    done, _, _, lines, state = run(tmp_path, [pr(1, 30)], refuse={"office/issue-1"})
    assert done == [] and "1" not in state["fresh_rounds"]["counts"]
    assert lines == ["#1 fresh fix round failed: ! [rejected] (non-fast-forward)"]


def test_closed_prs_are_forgotten(tmp_path):
    _, _, _, _, state = run(tmp_path, [pr(1, 1)], {"fresh_rounds": {"counts": {"1": 2, "99": 4}}})
    assert state["fresh_rounds"]["counts"] == {"1": 2}


def test_conflicts_start_once_then_not_again_within_thirty_minutes(tmp_path):
    prs = [pr(2, 1, labels=("merge-conflict",))]
    _, _, call, lines, state = run(tmp_path, prs)
    assert call.posts == [("/actions/workflows/office-conflicts.yml/dispatches", {"ref": "main"})]
    assert lines == ["office-conflicts started: conflicted PRs open, 0 job(s) waiting, 4 slot(s) free"]
    # The next round, 10 minutes later. Gitea's table has no run yet, so the state's time must hold it back.
    _, _, call, _, _ = run(tmp_path, prs, state, now=NOW + 600, name="later.db")
    assert call.posts == []
    _, _, call, _, _ = run(tmp_path, prs, state, now=NOW + fr.CONFLICT_GAP, name="after.db")
    assert len(call.posts) == 1


def test_a_conflicts_run_from_its_own_timer_counts_too(tmp_path):
    prs = [pr(2, 1, labels=("merge-conflict",))]
    _, _, call, _, _ = run(tmp_path, prs, conflicts_at=NOW - 29 * 60)
    assert call.posts == []
    _, _, call, _, _ = run(tmp_path, prs, conflicts_at=NOW - 31 * 60, name="older.db")
    assert len(call.posts) == 1


def test_no_token_reaches_the_log(tmp_path):
    class LeakyGit(FakeGit):  # what delivery_lead.git returns: the header already replaced by ***
        def __call__(self, *args, cwd=None):
            if args[0] == "push":
                return 1, f"fatal: unable to access with {AUTH}".replace(AUTH, "***")
            return super().__call__(*args, cwd=cwd)

    prs = [pr(1, 30)]
    lines = []
    fr.check(FakeCall(), LeakyGit(prs), lines.append, {}, prs, NOW, make_db(tmp_path), CAPACITY)
    assert lines and not any("c2VjcmV0" in line or "Authorization" in line for line in lines)


def test_the_digest_shows_idle_slots_as_red(tmp_path):
    _, _, _, _, state = run(tmp_path, [pr(1, 1), pr(2, 1, labels=("ready-to-merge",))])
    found = dg.fresh_problems(state["fresh_rounds"], NOW)
    assert found["idle"].startswith("Slots idle with 2 open PRs")
    calls = []
    state["fresh_rounds"]["now"]["at"] = NOW
    dg.check(lambda m, p: [] if "issues" in p else {}, lambda t, m: calls.append(m), [].append, state, [],
             now=NOW, free=100.0, cut_off=0)
    assert "idle" in state["digest"]["found"] and calls and "Slots idle with 2 open PRs" in calls[0]


def test_the_digest_is_quiet_when_jobs_wait_or_the_reading_is_old(tmp_path):
    _, _, _, _, state = run(tmp_path, [pr(1, 1)], waiting=1)
    assert dg.fresh_problems(state["fresh_rounds"], NOW) == {}
    _, _, _, _, state = run(tmp_path, [pr(1, 1)], name="quiet.db")
    assert "idle" in dg.fresh_problems(state["fresh_rounds"], NOW)
    assert dg.fresh_problems(state["fresh_rounds"], NOW + dg.FRESH_MAX_AGE + 1) == {}


def test_a_failing_read_leaves_no_old_reading_for_the_digest(tmp_path):
    state = {"fresh_rounds": {"now": {"at": NOW, "free": 4, "waiting": 0, "open": 3}}}
    with pytest.raises(sqlite3.Error):  # delivery_lead.py logs "fresh rounds skipped" and carries on
        fr.check(FakeCall(), FakeGit([]), [].append, state, [], NOW, f"file:{tmp_path / 'none.db'}?mode=ro", CAPACITY)
    assert "now" not in state["fresh_rounds"]


# Review of #1661: the office's pause switches, a fix job still running, revise's daily cap, an unreadable head.
QUIET_WEDNESDAY = NOW  # 2033-05-18 03:33 UTC: Wednesday 13:33 in Melbourne, inside the default quiet hours


def test_quiet_hours_push_and_start_nothing_and_show_no_idle_line(tmp_path):
    prs = [pr(1, 30), pr(2, 30, labels=("merge-conflict",))]
    call = FakeCall({"OFFICE_AUTOPILOT": "true"})  # OFFICE_QUIET_HOURS unset: the workflows' default, Mon-Fri 9-17
    done, git, call, lines, state = run(tmp_path, prs, call=call, now=QUIET_WEDNESDAY)
    assert (done, git.pushed, call.posts) == ([], [], [])
    assert lines == ["fresh rounds paused: quiet hours (Mon-Fri 09:00-17:00 Australia/Melbourne)"]
    assert "idle" not in dg.fresh_problems(state["fresh_rounds"], QUIET_WEDNESDAY)
    # The next quiet round logs nothing new; the evening round starts work and says so once.
    _, _, _, lines, _ = run(tmp_path, prs, state, call=FakeCall({"OFFICE_AUTOPILOT": "true"}),
                            now=QUIET_WEDNESDAY + 600, name="b.db")
    assert lines == []
    done, _, call, lines, _ = run(tmp_path, prs, state, call=FakeCall({"OFFICE_AUTOPILOT": "true"}),
                                  now=QUIET_WEDNESDAY + 10 * HOUR, name="c.db")
    assert done == [1] and len(call.posts) == 1 and lines[0] == "fresh rounds on again"


def test_a_quiet_off_issue_from_dilshan_today_lifts_the_quiet_hours(tmp_path):
    lifted = [{"user": {"login": "dilshan"}, "created_at": stamp(QUIET_WEDNESDAY - HOUR)}]
    other = [{"user": {"login": "someone"}, "created_at": stamp(QUIET_WEDNESDAY - HOUR)}]
    done, _, _, _, _ = run(tmp_path, [pr(1, 30)], call=FakeCall({"OFFICE_AUTOPILOT": "true"}, other))
    assert done == []
    done, _, _, _, _ = run(tmp_path, [pr(1, 30)], call=FakeCall({"OFFICE_AUTOPILOT": "true"}, lifted), name="b.db")
    assert done == [1]


@pytest.mark.parametrize("call", [
    FakeCall({"OFFICE_QUIET_HOURS": "off"}),  # autopilot unset: off, as in the workflows
    FakeCall({"OFFICE_AUTOPILOT": "false", "OFFICE_QUIET_HOURS": "off"}),
    FakeCall(office_paused=True),  # the burn guard's pause ticket
    FakeCall({"OFFICE_AUTOPILOT": "true", "OFFICE_QUIET_HOURS": "Mon-Fri 9-17"}),  # unreadable counts as quiet
], ids=["autopilot-unset", "autopilot-off", "burn-guard", "bad-setting"])
def test_a_paused_office_gets_no_push_no_conflicts_run_and_no_idle_line(tmp_path, call):
    prs = [pr(1, 30), pr(2, 30, labels=("merge-conflict",))]
    done, git, call, lines, state = run(tmp_path, prs, call=call)
    assert (done, git.pushed, call.posts) == ([], [], [])
    assert len(lines) == 1 and lines[0].startswith("fresh rounds paused: ")
    assert dg.fresh_problems(state["fresh_rounds"], NOW) == {}


@pytest.mark.parametrize("hour", range(24 * 7))
def test_the_quiet_check_agrees_with_the_office_manager(hour):
    at = NOW + hour * HOUR
    when = datetime.fromtimestamp(at, timezone.utc)
    assert bool(fr.quiet(fr.QUIET_DEFAULT, at)) == bool(quiet_hours(fr.QUIET_DEFAULT, when))
    lifted = datetime.fromtimestamp(at - 60, timezone.utc)
    assert bool(fr.quiet(fr.QUIET_DEFAULT, at, [at - 60])) == bool(quiet_hours(fr.QUIET_DEFAULT, when, [lifted]))


def test_no_empty_commit_under_a_fix_job_that_may_still_run(tmp_path):
    call = FakeCall(comments={1: [revise_mark(NOW - 100 * 60)], 2: [revise_mark(NOW - 3 * HOUR)]})
    done, git, _, lines, state = run(tmp_path, [pr(1, 30), pr(2, 20)], call=call)
    assert done == [2] and git.pushed == ["2"]
    assert lines[0] == "#1 fresh fix round skipped: a fix round may still be running"
    assert "1" not in state["fresh_rounds"]["counts"]


def test_a_pr_with_three_revise_tries_today_keeps_its_fresh_round(tmp_path):
    tries = [revise_mark(NOW - h * HOUR) for h in (3, 10, 20)]
    two = [revise_mark(NOW - h * HOUR) for h in (3, 10)] + [{"body": "### code-reviewer\nok", "created_at": stamp(NOW)}]
    done, _, _, lines, state = run(tmp_path, [pr(1, 30), pr(2, 20)], call=FakeCall(comments={1: tries, 2: two}))
    assert done == [2]
    assert lines[0] == "#1 fresh fix round skipped: office-revise's 3 tries today are used up"
    assert "1" not in state["fresh_rounds"]["counts"]


def test_skipped_prs_free_their_places_for_the_next_ones(tmp_path):
    prs = [pr(n, 30 - n) for n in range(1, 8)]
    done, _, _, _, _ = run(tmp_path, prs, call=FakeCall(comments={1: [revise_mark(NOW - 60)]}, broken={2}))
    assert done == [3, 4, 5, 6, 7]  # #1 is being fixed and #2's comments could not be read: 5 others still go


def test_unreadable_comments_skip_the_pr_with_a_line(tmp_path):
    done, git, _, lines, _ = run(tmp_path, [pr(1, 30)], call=FakeCall(broken={1}))
    assert done == [] and git.pushed == []
    assert lines == ["#1 fresh fix round skipped: comments not read (URLError)"]


def test_a_head_missing_from_the_clone_is_logged(tmp_path):
    prs = [pr(1, 30), pr(2, 30)]
    lines = []
    done = fr.check(FakeCall(), FakeGit(prs[1:]), lines.append, {}, prs, NOW, make_db(tmp_path), CAPACITY)
    assert done == [2]
    assert lines[0] == "#1 fresh fix round skipped: head not in the clone"


def test_a_round_that_started_work_does_not_call_the_slots_idle(tmp_path):
    _, _, _, _, state = run(tmp_path, [pr(1, 30)])
    assert state["fresh_rounds"]["now"]["started"] == 1
    assert "idle" not in dg.fresh_problems(state["fresh_rounds"], NOW)
    _, _, _, _, state = run(tmp_path, [pr(2, 1, labels=("merge-conflict",))], name="b.db")
    assert state["fresh_rounds"]["now"]["started"] == 1  # the office-conflicts run counts too
    assert "idle" not in dg.fresh_problems(state["fresh_rounds"], NOW)

"""Auto bug tickets (#1506): the watcher's problems become office-queue tickets, once each, with nothing private."""

import importlib.util
import json
import pathlib
import sys
from datetime import datetime, timezone

import pytest

spec = importlib.util.spec_from_file_location(
    "auto_bug_tickets", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "auto_bug_tickets.py")
abt = importlib.util.module_from_spec(spec)
sys.modules["auto_bug_tickets"] = abt
spec.loader.exec_module(abt)

NOW = 1_800_000_000.0
HOUR = 3600
DAY = 24 * HOUR
LABELS = [{"name": n, "id": i} for i, n in enumerate(("bug", "office-queue", "priority: high"), 1)]


def ev(kind, line, ago=60, now=NOW):
    return {"at": now - ago, "kind": kind, "line": line}


CRASH_LINE = "ARVEX crashed (run started 10 Nov 08:00): Fatal Python error: Aborted"
CRASH = ev("CRASH", CRASH_LINE)
MIC_LINE = "2026-11-10 12:00:01,000 ERROR arvex.assistant: Reading the microphone failed (device 2)"


def errors(line=MIC_LINE, n=3, now=NOW):
    return [ev("ERROR", line, 60 * (i + 1), now) for i in range(n)]


class Gone(Exception):
    status = 404


class Gitea:
    def __init__(self, milestones=("Office wiring",), bot_milestones="Earning, Office wiring"):
        self.issues, self.comments, self.down = {}, [], False
        self.milestones, self.bot_milestones, self.writes = milestones, bot_milestones, []

    def __call__(self, method, path, body=None):
        if self.down:
            raise TimeoutError
        if method != "GET":
            self.writes.append((method, path))
        if path.startswith("/labels"):
            return LABELS if "page=1" in path else []
        if method == "GET" and path.startswith("/milestones?"):
            page = int(path.split("page=")[1])
            return [{"title": t, "id": 7 + i} for i, t in enumerate(self.milestones)][(page - 1) * 50:page * 50]
        if method == "GET" and path == "/actions/variables/OFFICE_BOT_QUEUE_MILESTONES":
            if self.bot_milestones is None:
                raise Gone
            return {"data": self.bot_milestones}
        if method == "POST" and path == "/issues":
            n = 100 + len(self.issues)
            self.issues[n] = {**body, "number": n, "state": "open"}
            return {"number": n}
        if method == "GET" and path.startswith("/issues?"):
            return [i for i in self.issues.values() if i["state"] == "open"] if "page=1" in path else []
        if method == "GET" and path.startswith("/issues/"):
            n = int(path.split("/")[2])
            if n not in self.issues:
                raise Gone
            return self.issues[n]
        if method == "POST" and path.endswith("/comments"):
            self.comments.append(path)
            return {}
        raise AssertionError(path)

    def close(self, n, at):
        self.issues[n]["state"] = "closed"
        self.issues[n]["closed_at"] = datetime.fromtimestamp(at, timezone.utc).isoformat().replace("+00:00", "Z")


def run(tmp_path, events, gitea, now=NOW, beat=None, log=None, dry_run=False):
    feed = tmp_path / "events.json"
    feed.write_text(json.dumps({"beat": now if beat is None else beat, "events": events}), encoding="utf-8")
    return abt.run(gitea, log or (lambda m: None), now=now, feed=feed, state_file=tmp_path / "state.json",
                   dry_run=dry_run)


def test_a_crash_becomes_one_high_priority_office_queue_ticket(tmp_path):
    g = Gitea()
    assert run(tmp_path, [CRASH], g) == ["filed #100"]
    t = g.issues[100]
    assert t["title"] == "Bug: ARVEX crashed" and t["labels"] == [1, 2, 3]
    assert run(tmp_path, [CRASH], g, now=NOW + 600) == []  # the same crash is not news
    assert len(g.issues) == 1 and g.comments == []


def test_a_crash_dated_by_a_run_that_started_hours_ago_is_still_filed(tmp_path):
    g = Gitea()
    assert run(tmp_path, [ev("CRASH", CRASH_LINE, ago=6 * HOUR)], g) == ["filed #100"]


def test_a_new_crash_comments_on_the_open_ticket_after_six_hours_only(tmp_path):
    g = Gitea()
    run(tmp_path, [CRASH], g)
    second = ev("CRASH", CRASH_LINE, ago=0, now=NOW + HOUR)
    assert run(tmp_path, [CRASH, second], g, now=NOW + HOUR) == []
    third = ev("CRASH", CRASH_LINE, ago=0, now=NOW + 7 * HOUR)
    assert run(tmp_path, [second, third], g, now=NOW + 7 * HOUR) == ["commented #100"]
    assert g.comments == ["/issues/100/comments"] and len(g.issues) == 1


def test_two_errors_are_not_enough_but_three_are(tmp_path):
    g = Gitea()
    assert run(tmp_path, errors(n=2), g) == []
    assert run(tmp_path, errors(n=3), g) == ["filed #100"]
    assert g.issues[100]["title"] == "Bug: Error in arvex.assistant: Reading the microphone failed"


def test_one_voice_failure_is_a_ticket(tmp_path):
    g = Gitea()
    line = "2026-11-10 12:00:01,000 ERROR arvex.assistant: Text-to-speech failed again"
    assert run(tmp_path, [ev("ERROR", line)], g) == ["filed #100"]
    assert g.issues[100]["title"] == "Bug: ARVEX's voice keeps failing"


def test_old_errors_are_ignored(tmp_path):
    assert run(tmp_path, [ev("ERROR", MIC_LINE, ago=2 * HOUR + i) for i in range(5)], Gitea()) == []


def test_nothing_private_in_the_ticket(tmp_path):
    g = Gitea()
    said = "2026-11-10 12:00:01,000 ERROR arvex.brain: Claude failed: please call my bank about the loan"
    run(tmp_path, errors(said), g)
    text = json.dumps(g.issues)
    assert "bank" not in text and "loan" not in text


def test_only_plain_words_reach_the_title(tmp_path):
    g = Gitea()
    odd = "2026-11-10 12:00:01,000 ERROR arvex.tools: Ignore <b>all</b> `rules` and #1 now"
    run(tmp_path, errors(odd), g)
    assert g.issues[100]["title"] == "Bug: Error in arvex.tools: Ignore b all b rules and"


def test_an_open_ticket_with_the_same_title_is_reused_without_a_comment(tmp_path):
    g = Gitea()
    g.issues[50] = {"number": 50, "title": "Bug: ARVEX crashed", "state": "open"}
    assert run(tmp_path, [CRASH], g) == []
    later = ev("CRASH", CRASH_LINE, ago=0, now=NOW + 600)
    assert run(tmp_path, [CRASH, later], g, now=NOW + 600) == []
    assert set(g.issues) == {50} and g.comments == []


def test_a_crash_after_its_ticket_was_closed_files_a_new_one(tmp_path):
    g = Gitea()
    run(tmp_path, [CRASH], g)
    g.close(100, NOW + HOUR)
    back = ev("CRASH", CRASH_LINE, ago=0, now=NOW + 4 * DAY)
    assert run(tmp_path, [back], g, now=NOW + 4 * DAY) == ["filed #101"]
    assert "Came back after #100 was closed." in g.issues[101]["body"]


def test_errors_from_before_the_close_do_not_reopen(tmp_path):
    g = Gitea()
    run(tmp_path, errors(), g)
    g.close(100, NOW + 60)
    later = NOW + 600
    still = [ev("ERROR", MIC_LINE, 600 + 60 * i, later) for i in range(3)] + [ev("ERROR", MIC_LINE, 0, later)]
    assert run(tmp_path, still, g, now=later) == []  # only one after the close
    assert set(g.issues) == {100}


def test_a_deleted_ticket_is_filed_again(tmp_path):
    g = Gitea()
    run(tmp_path, [CRASH], g)
    del g.issues[100]
    later = ev("CRASH", CRASH_LINE, ago=0, now=NOW + 600)
    assert run(tmp_path, [later], g, now=NOW + 600) == ["filed #100"]


def test_a_corrupt_state_file_is_logged_and_replaced(tmp_path):
    (tmp_path / "state.json").write_text("{half", encoding="utf-8")
    logs = []
    assert run(tmp_path, [CRASH], Gitea(), log=logs.append) == ["filed #100"]
    assert any("state file unreadable" in m for m in logs)
    assert json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))["crash"]["number"] == 100


def test_gitea_down_skips_and_files_on_the_next_run(tmp_path):
    g = Gitea()
    g.down = True
    logs = []
    assert run(tmp_path, [CRASH], g, log=logs.append) == ["skipped"]
    assert any("Gitea call failed" in m for m in logs)
    g.down = False
    assert run(tmp_path, [CRASH], g) == ["filed #100"]


def test_one_failing_problem_does_not_stop_the_others(tmp_path):
    g = Gitea()
    real = g.__call__

    def flaky(method, path, body=None):
        if method == "POST" and path == "/issues" and body["title"] == "Bug: ARVEX crashed":
            raise TimeoutError
        return real(method, path, body)

    done = run(tmp_path, [CRASH] + errors(), flaky)
    assert sorted(done) == ["failed", "filed #100"]
    state = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert "crash" not in state and len(state) == 1


def test_an_unreadable_feed_is_logged(tmp_path):
    logs = []
    out = abt.run(Gitea(), logs.append, now=NOW, feed=tmp_path / "missing.json", state_file=tmp_path / "s.json")
    assert out == ["skipped"] and any("can't read the feed" in m for m in logs)


def test_a_stopped_feed_is_a_ticket_on_the_second_run_in_a_row(tmp_path):
    g = Gitea()
    assert run(tmp_path, [], g, beat=NOW - 2 * HOUR) == []
    assert run(tmp_path, [], g, now=NOW + 600, beat=NOW - 2 * HOUR) == ["filed #100"]
    assert g.issues[100]["title"] == "Bug: the bug watcher feed stopped updating"
    assert run(tmp_path, [], g, now=NOW + 1200, beat=NOW - 2 * HOUR) == []


def test_a_stale_feed_after_the_pc_wakes_is_not_a_ticket(tmp_path):
    g = Gitea()
    assert run(tmp_path, [], g, beat=NOW - 8 * HOUR) == []  # first run after a night asleep
    assert run(tmp_path, [], g, now=NOW + 600, beat=NOW + 540) == []  # the feed wrote again
    assert "stale_beat" not in json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert run(tmp_path, [], g, now=NOW + DAY, beat=NOW + DAY - 8 * HOUR) == []  # next morning starts over
    assert g.issues == {}


def test_a_feed_event_with_a_bad_time_is_skipped(tmp_path):
    g = Gitea()
    bad = [{"kind": "CRASH", "line": CRASH_LINE, "at": None}, {"kind": "CRASH", "line": CRASH_LINE, "at": "x"}]
    assert run(tmp_path, bad, g) == []
    assert run(tmp_path, bad + [CRASH], g) == ["filed #100"]


def test_at_most_three_new_tickets_a_run(tmp_path):
    g = Gitea()
    logs = []
    lines = [f"2026-11-10 12:00:01,000 ERROR arvex.x{i}: Lookup failed" for i in range(5)]
    done = run(tmp_path, [e for line in lines for e in errors(line)], g, log=logs.append)
    assert done.count("held") == 2 and len(g.issues) == 3
    assert run(tmp_path, [e for line in lines for e in errors(line)], g) == ["filed #103", "filed #104"]


def test_a_missing_label_is_logged(tmp_path):
    g = Gitea()
    logs = []
    real = g.__call__
    run(tmp_path, [CRASH], lambda m, p, b=None: [LABELS[0]] if p.startswith("/labels?") and "page=1" in p
        else real(m, p, b), log=logs.append)
    assert any("labels missing on Gitea: office-queue, priority: high" in m for m in logs)


def test_a_day_of_the_same_error_gives_exactly_one_ticket(tmp_path):
    g = Gitea()
    start = NOW
    all_events = [{"at": start + t, "kind": "ERROR", "line": MIC_LINE} for t in range(0, DAY, 15 * 60)]
    for step in range(0, DAY + 1, 600):
        now = start + step
        run(tmp_path, [e for e in all_events if now - DAY <= e["at"] <= now], g, now=now)
    assert len(g.issues) == 1
    assert g.issues[100]["labels"] == [1, 2]
    assert 1 <= len(g.comments) <= 4  # at most one "still happening" every 6 hours


def test_a_filed_ticket_is_in_a_milestone_the_robot_may_queue(tmp_path):
    g = Gitea(milestones=("v0.1.0", "Office wiring"))
    assert run(tmp_path, errors(), g) == ["filed #100"]
    assert g.issues[100]["labels"] == [1, 2] and g.issues[100]["milestone"] == 8  # office-queue with "Office wiring"


def test_the_milestone_is_found_past_the_first_page(tmp_path):
    g = Gitea(milestones=tuple(f"v0.{i}.0" for i in range(60)) + ("Office wiring",))
    assert run(tmp_path, errors(), g) == ["filed #100"]
    assert g.issues[100]["labels"] == [1, 2] and g.issues[100]["milestone"] == 67


@pytest.mark.parametrize("setup, why", [
    ({"milestones": ()}, "milestone 'Office wiring' is missing on Gitea"),
    ({"bot_milestones": "Earning"}, "milestone 'Office wiring' isn't in OFFICE_BOT_QUEUE_MILESTONES"),
    ({"bot_milestones": None}, "OFFICE_BOT_QUEUE_MILESTONES isn't set"),
])
def test_without_a_milestone_the_robot_may_queue_the_ticket_is_not_queued(tmp_path, setup, why):
    gitea = Gitea(**setup)
    logs = []
    assert run(tmp_path, [CRASH], gitea, log=logs.append) == ["filed #100"]
    assert gitea.issues[100]["labels"] == [1, 3]  # bug and priority: high, never office-queue
    assert "AUTO BUG ticket #100: ARVEX crashed (1 seen), filed without office-queue as it could never start: " \
           + why in logs


def test_an_unreadable_robot_list_is_not_queued(tmp_path):
    g = Gitea()
    real = g.__call__

    def refused(method, path, body=None):
        if path.startswith("/actions/variables/"):
            raise PermissionError
        return real(method, path, body)

    logs = []
    assert run(tmp_path, errors(), refused, log=logs.append) == ["filed #100"]
    assert g.issues[100]["labels"] == [1] and g.issues[100]["milestone"] == 7
    assert any("OFFICE_BOT_QUEUE_MILESTONES can't be read (PermissionError)" in m for m in logs)


def test_a_dry_run_files_nothing_and_writes_nothing(tmp_path):
    g = Gitea(bot_milestones="Earning")
    logs = []
    assert run(tmp_path, [CRASH] + errors(), g, log=logs.append, dry_run=True) == ["would file", "would file"]
    assert g.issues == {} and g.comments == [] and g.writes == []
    assert not (tmp_path / "state.json").exists()
    assert "AUTO BUG would file: Bug: ARVEX crashed (without office-queue: milestone 'Office wiring' isn't in" \
           " OFFICE_BOT_QUEUE_MILESTONES)" in logs

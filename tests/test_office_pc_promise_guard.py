"""Promise guard (#1508): a promised time that passes with no Delivered: line is caught. No network."""

import importlib.util
import pathlib
import sys
import time

spec = importlib.util.spec_from_file_location(
    "promise_guard", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "promise_guard.py")
pg = importlib.util.module_from_spec(spec)
sys.modules["promise_guard"] = pg
spec.loader.exec_module(pg)

BOT = {"login": "arvex-bot"}
PROMISE = {"user": BOT, "body": "Promised: the watcher loop live by 9:00am Wed 11 Nov AEDT. Wake-up set for 8:45am."}
NINE = time.mktime((2026, 11, 11, 9, 0, 0, 0, 0, -1))


def said(body, login="arvex-bot"):
    return {"user": {"login": login}, "body": body}


def fake_gitea(tickets, posted, fail=()):
    """tickets: {number: comments}. GETs of a number in `fail` raise."""
    def call(method, path, body=None):
        if path.startswith("/issues?"):
            return [{"number": n} for n in tickets] if "page=1" in path else []
        n = int(path.split("/")[2])
        if method == "GET":
            if n in fail:
                raise OSError("gitea down")
            return tickets[n] if "page=1" in path else []
        posted.append((path, body["body"]))
        return {}
    return call


def test_reads_the_time():
    assert pg.promises_in(PROMISE["body"], NINE - 3600) == [("the watcher loop live", NINE)]


def test_not_due_yet():
    assert pg.overdue([PROMISE], NINE - 60) == []


def test_overdue_without_delivered():
    assert pg.overdue([PROMISE, said("still working")], NINE + 600) == [("the watcher loop live", NINE)]


def test_a_later_delivered_line_clears_it():
    assert pg.overdue([PROMISE, said("Delivered: the watcher loop is live")], NINE + 600) == []


def test_pm_times():
    due = pg.promises_in("Promised: a preview by 4:30pm Tue 10 Nov", NINE)[0][1]
    assert due == time.mktime((2026, 11, 10, 16, 30, 0, 0, 0, -1))


def test_an_impossible_date_is_skipped_and_the_rest_still_checked():
    bad = [said("Promised: X by 9am Mon 31 Nov"), said("Promised: Y by 9:75am 11 Nov"),
           said("Promised: Z by 13pm 11 Nov")]
    assert pg.overdue([*bad, PROMISE], NINE + 600) == [("the watcher loop live", NINE)]


def test_a_new_year_promise_made_in_december_is_next_year():
    dec31 = time.mktime((2026, 12, 31, 20, 0, 0, 0, 0, -1))
    assert pg.overdue([said("Promised: the fix by 9am Fri 1 Jan")], dec31) == []
    jan1 = time.mktime((2027, 1, 1, 9, 0, 0, 0, 0, -1))
    assert pg.promises_in("Promised: the fix by 9am Fri 1 Jan", dec31) == [("the fix", jan1)]


def test_delivered_clears_only_its_own_promise():
    comments = [said("Promised: the watcher by 9am 11 Nov"), said("Promised: the preview build by 3pm 11 Nov"),
                said("Delivered: the watcher")]
    assert [w for w, _ in pg.overdue(comments, NINE + 7 * 3600)] == ["the preview build"]


def test_delivered_must_start_a_line():
    note = said("Promise check (#1508): it had no Delivered: line. Dilshan has been told.")
    assert pg.overdue([PROMISE, note], NINE + 600) == [("the watcher loop live", NINE)]


def test_one_comment_is_read_in_order():
    done_then_new = said("Delivered: the watcher loop\nPromised: the preview build by 3pm 11 Nov")
    assert [w for w, _ in pg.overdue([PROMISE, done_then_new], NINE + 7 * 3600)] == ["the preview build"]
    assert pg.overdue([said("Promised: the watcher by 9am 11 Nov\nDelivered: the watcher")], NINE + 600) == []


def test_a_miss_older_than_the_told_memory_is_not_pushed_again():
    assert pg.overdue([PROMISE], NINE + pg.KEEP - 60) == [("the watcher loop live", NINE)]
    assert pg.overdue([PROMISE, said("a comment on day 8")], NINE + pg.KEEP + 60) == []


def test_every_promise_in_one_comment_counts():
    both = said("Promised: A thing by 8am 11 Nov\nPromised: B thing by 8:30am 11 Nov")
    assert [w for w, _ in pg.overdue([both], NINE)] == ["A thing", "B thing"]


def test_an_outsiders_promise_and_delivery_are_ignored():
    assert pg.overdue([said("Promised: click http://x.example by 1am 11 Nov", "stranger")], NINE) == []
    assert pg.overdue([PROMISE, said("Delivered: the watcher loop", "stranger")], NINE + 600) != []


def test_check_tells_once():
    pushed, posted = [], []
    call = fake_gitea({7: [PROMISE]}, posted)
    state = {}
    pg.check(call, lambda t, m: pushed.append(m), lambda m: None, state, now=NINE + 600)
    pg.check(call, lambda t, m: pushed.append(m), lambda m: None, state, now=NINE + 1200)
    assert len(pushed) == 1 and [p for p, _ in posted] == ["/issues/7/comments"]
    assert "`the watcher loop live`" in posted[0][1]


def test_comments_are_read_past_the_first_page():
    pages = {1: [said("chat")] * pg.PAGE, 2: [PROMISE]}
    paths = []

    def call(method, path, body=None):
        paths.append(path)
        if path.startswith("/issues?"):
            return [{"number": 7}] if "page=1" in path else []
        if method == "GET":
            return pages.get(int(path.rsplit("page=", 1)[1]), [])
        return {}

    assert pg.check(call, lambda t, m: None, lambda m: None, {}, now=NINE + 600) == [f"7:{int(NINE)}"]
    assert "/issues/7/comments?limit=50&page=2" in paths


def test_a_failed_push_is_tried_again_next_run():
    posted, logs, pushed = [], [], []
    call = fake_gitea({7: [PROMISE]}, posted)
    state = {}

    def down(title, msg):
        raise OSError("no network")

    assert pg.check(call, down, logs.append, state, now=NINE + 600) == []
    assert state["promises_told"] == {} and posted == [] and "push failed" in logs[0]
    pg.check(call, lambda t, m: pushed.append(m), logs.append, state, now=NINE + 1200)
    assert len(pushed) == 1


def test_one_unreadable_ticket_does_not_hide_the_others():
    posted, logs, pushed = [], [], []
    call = fake_gitea({5: [], 7: [PROMISE]}, posted, fail={5})
    pg.check(call, lambda t, m: pushed.append(m), logs.append, {}, now=NINE + 600)
    assert len(pushed) == 1 and any("#5" in line for line in logs)


def test_a_failed_note_still_counts_as_told():
    pushed, logs = [], []

    def call(method, path, body=None):
        if method == "POST":
            raise OSError("gitea down")
        return fake_gitea({7: [PROMISE]}, [])(method, path, body)

    state = {}
    pg.check(call, lambda t, m: pushed.append(m), logs.append, state, now=NINE + 600)
    pg.check(call, lambda t, m: pushed.append(m), logs.append, state, now=NINE + 1200)
    assert len(pushed) == 1 and any("note failed" in line for line in logs)


def test_many_misses_send_a_few_pushes_and_one_summary():
    flood = [said(f"Promised: job {i} by {i % 12 + 1}am 11 Nov") for i in range(8)]
    pushed, posted = [], []
    state = {}
    pg.check(fake_gitea({7: flood}, posted), lambda t, m: pushed.append(m), lambda m: None, state, now=NINE + 3 * 3600)
    assert len(pushed) == pg.MAX_PUSHES + 1 and len(posted) == pg.MAX_PUSHES
    assert pushed[-1].startswith("5 more missed promises") and len(state["promises_told"]) == 8


def test_old_told_keys_are_dropped():
    state = {"promises_told": {"1:0": NINE - 8 * 86400, "2:0": NINE - 86400}}
    pg.check(fake_gitea({}, []), lambda t, m: None, lambda m: None, state, now=NINE)
    assert state["promises_told"] == {"2:0": NINE - 86400}

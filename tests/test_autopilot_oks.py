"""The final-OK queue (#976): items wait for a yes, money and ID never run, calm reminders, 7-day expiry."""

from datetime import datetime, timedelta

import pytest

from arvex.autopilot.oks import APPROVED, EXPIRED, MAX_ITEMS, OkQueue, item_line, waiting_line

START = datetime(2026, 10, 28, 9, 0)


class Clock:
    def __init__(self):
        self.now = START

    def __call__(self):
        return self.now


def make(tmp_path):
    clock = Clock()
    return OkQueue(tmp_path / "oks.json", clock=clock), clock


def test_an_item_waits_until_yes_and_is_added_once(tmp_path):
    q, _ = make(tmp_path)
    assert q.ask("publish", "the budget planner", "gumroad:planner") is False
    assert q.ask("publish", "the budget planner", "gumroad:planner") is False
    assert len(q.waiting()) == 1
    q.approve(q.waiting()[0].id)
    assert q.ask("publish", "the budget planner", "gumroad:planner") is True
    q.done("gumroad:planner")
    assert q.ask("publish", "the budget planner", "gumroad:planner") is False  # a new item now


def test_money_and_id_never_run(tmp_path):
    q, _ = make(tmp_path)
    for kind in ("money", "id"):
        q.ask(kind, f"{kind} step")
        item = next(i for i in q.waiting() if i.kind == kind)
        q.approve(item.id)
        assert item.status == APPROVED and q.ask(kind, f"{kind} step") is False


def test_unknown_kind_is_refused(tmp_path):
    q, _ = make(tmp_path)
    with pytest.raises(ValueError):
        q.ask("delete", "everything")


def test_saved_and_loaded(tmp_path):
    q, clock = make(tmp_path)
    q.ask("send", "2 buyer reply drafts")
    q.reminder()
    q.save()
    again = OkQueue(tmp_path / "oks.json", clock=clock)
    again.load()
    assert [i.summary for i in again.waiting()] == ["2 buyer reply drafts"]
    assert again.last_reminder == START


def test_a_broken_file_starts_empty(tmp_path):
    (tmp_path / "oks.json").write_text("{not json", encoding="utf-8")
    q, _ = make(tmp_path)
    q.load()
    assert q.waiting() == []


def test_nudges_every_five_minutes_until_an_answer_then_only_for_new_items(tmp_path):
    q, clock = make(tmp_path)
    assert q.reminder() is None  # nothing waiting
    q.ask("send", "2 buyer reply drafts")
    q.ask("upload", "a finished Short")
    assert q.reminder() == "Two things are waiting for your OK."
    clock.now += timedelta(minutes=4)
    assert q.reminder() is None
    clock.now += timedelta(minutes=1)
    assert q.reminder() == "Two things are waiting for your OK."
    q.snooze()  # "not now" (or any answer)
    clock.now += timedelta(hours=3)
    assert q.reminder() is None  # he has heard about both
    clock.now += timedelta(minutes=1)
    q.ask("publish", "a gig swap")
    assert q.reminder() == "Three things are waiting for your OK."


def test_one_last_reminder_then_expiry_after_seven_days(tmp_path):
    q, clock = make(tmp_path)
    q.ask("publish", "a gig swap")
    q.reminder()
    q.answered()
    clock.now += timedelta(days=6, minutes=1)
    assert q.reminder() == "One thing waiting for your OK goes away tomorrow."
    clock.now += timedelta(hours=1)
    assert q.reminder() is None  # the last call goes out once, and he had already answered
    clock.now += timedelta(days=1)
    gone = q.expire()
    assert [i.status for i in gone] == [EXPIRED] and q.waiting() == []


def test_summaries_are_short_and_lines_read_well(tmp_path):
    q, _ = make(tmp_path)
    q.ask("send", "a " * 200)
    assert len(q.waiting()[0].summary) <= 80
    q2, _ = make(tmp_path / "b")
    q2.ask("money", "buy Upwork Connects")
    assert item_line(q2.waiting()[0]) == "buy Upwork Connects, which you do by hand"
    assert waiting_line([]) == "Nothing is waiting for your OK."
    assert waiting_line(q2.waiting()) == "One thing is waiting for your OK."


def test_finished_items_are_capped_live_ones_never(tmp_path):
    q, _ = make(tmp_path)
    for n in range(MAX_ITEMS + 20):
        q.ask("send", f"draft {n}", f"r{n}")
        q.drop(q.waiting()[0].id)
    q.ask("send", "still waiting", "live")
    q.save()
    assert len(q.items) == MAX_ITEMS and [i.ref for i in q.waiting()] == ["live"]


def test_an_approved_item_no_job_picked_up_expires_too(tmp_path):
    q, clock = make(tmp_path)
    q.ask("send", "2 buyer reply drafts", "batch-1")
    q.approve(q.waiting()[0].id)
    clock.now += timedelta(days=7)
    assert [i.ref for i in q.expire()] == ["batch-1"]
    assert q.ask("send", "2 buyer reply drafts", "batch-1") is False  # a fresh item, not the old yes


def test_saves_from_many_threads_never_lose_an_item_or_break_the_file(tmp_path):
    """G#408: jobs save from worker threads while the loop keeps adding items."""
    import json
    import threading

    q, _ = make(tmp_path)
    errors = []

    def saver():
        try:
            for _ in range(20):
                q.save()
        except Exception as exc:  # a clash on the temp file would show here
            errors.append(exc)

    threads = [threading.Thread(target=saver) for _ in range(4)]
    for t in threads:
        t.start()
    for n in range(50):
        q.ask("send", f"draft {n}", f"r{n}")
    for t in threads:
        t.join()
    q.save()
    assert errors == []
    saved = json.loads((tmp_path / "oks.json").read_text(encoding="utf-8"))
    assert len(saved["items"]) == 50 == len(q.items)
    assert not list(tmp_path.glob("*.tmp"))


def test_a_save_never_drops_an_item_added_while_it_writes(tmp_path, monkeypatch):
    import arvex.autopilot.oks as oks_module

    q, _ = make(tmp_path)
    q.ask("send", "first", "a")
    real_dumps = oks_module.json.dumps

    def slow_dumps(*args, **kwargs):
        q.ask("send", "added during the save", "b")  # as the event loop would, mid-save
        return real_dumps(*args, **kwargs)

    monkeypatch.setattr(oks_module.json, "dumps", slow_dumps)
    q.save()
    monkeypatch.setattr(oks_module.json, "dumps", real_dumps)
    assert [i.ref for i in q.items] == ["a", "b"]
    q.save()
    fresh = OkQueue(tmp_path / "oks.json")
    fresh.load()
    assert [i.ref for i in fresh.items] == ["a", "b"]


def test_a_bad_date_is_skipped_and_the_rest_still_nudge(tmp_path, caplog):
    """G#411: one broken item in oks.json never stops the reminders for the others."""
    import json

    good = {"id": 1, "kind": "send", "summary": "2 drafts", "ref": "mail", "created": "2026-10-28T08:00:00"}
    broken = [dict(good, id=2, ref="x", created="yesterday"), dict(good, id=3, ref="y", created=None),
              {"id": 4, "kind": "send"}, "not an item", dict(good, id=5, ref="z", created="2026-10-28T08:00:00+11:00")]
    (tmp_path / "oks.json").write_text(json.dumps({"items": [good, *broken]}), encoding="utf-8")
    q, _ = make(tmp_path)
    q.load()
    assert [i.ref for i in q.items] == ["mail", "z"]
    assert "skipped item 2" in caplog.text and "skipped item 3" in caplog.text
    assert q.items[1].created_at.tzinfo is None  # a zoned date is read as local clock time
    q.expire()
    assert q.reminder() == "Two things are waiting for your OK."

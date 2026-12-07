"""The offline push for PRIVATE says what to do, and no offline push repeats within the hour (#2358)."""

from tests.test_office_pc_runner_guard import NOW, make_db, rg

TODO = "Open the PRIVATE thread and type: restart the runner."


def offline(tmp_path):
    runners = [(1, "PRIVATE", 0, NOW - 1800), (2, "DILSHAN-2", 0, NOW - 1800)]
    return make_db(tmp_path, runners, [])


def test_the_private_offline_push_ends_with_the_one_thing_to_do(tmp_path):
    found = dict(rg.problems(lambda m, p: [], NOW, offline(tmp_path), paused=set(), draining=set()))
    assert found["offline:PRIVATE"] == f"Runner PRIVATE has been offline for 30 minutes. {TODO}"
    assert found["offline:DILSHAN-2"] == "Runner DILSHAN-2 has been offline for 30 minutes."  # unchanged


def test_the_same_offline_push_is_not_sent_twice_within_an_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(rg, "paused_runners", lambda: set())
    monkeypatch.setattr(rg, "draining_runners", lambda now: set())
    db, state, pushed = offline(tmp_path), {}, []
    for minute in range(0, 61, 10):  # the delivery lead's rounds, every 10 minutes for an hour
        rg.check(lambda m, p: [], lambda title, text: pushed.append(text), lambda line: None, state,
                 NOW + minute * 60, db)
    assert sum(TODO in text for text in pushed) == 1
    assert len(pushed) == 2  # PRIVATE and DILSHAN-2, once each
    rg.check(lambda m, p: [], lambda title, text: pushed.append(text), lambda line: None, state,
             NOW + rg.REPEAT, db)
    assert sum(TODO in text for text in pushed) == 2  # still down 2 hours on: said again

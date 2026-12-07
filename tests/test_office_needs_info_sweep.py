"""The needs-info sweep's choice and its log (#2373): pure, a fixed clock. No Gitea."""

from datetime import date, datetime, timedelta, timezone

import pytest

from arvex.watch.needs_info_log import log_line, moved_line, moved_on, ready_line, ready_on, swept_numbers
from scripts.office.needs_info_sweep import (
    MARK,
    MAX_PER_RUN,
    READY_TARGET,
    Move,
    comment_text,
    plan,
    setting,
    switched_on,
    was_swept,
)
from scripts.office_manager import Ticket

T0 = datetime(2026, 10, 1, 9, 0, tzinfo=timezone.utc)
NOW = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)


def parked(number, *labels, days=0, title=None):
    return Ticket(number=number, title=title or f"Ticket {number}", body="", author="arvex-bot",
                  labels={"needs-info", *labels}, milestone="v0.1.0", created_at=T0 + timedelta(days=days))


def choose(tickets, ready=3, on=True, pr_refs=(), swept=(), can_queue=lambda t: True, **limits):
    return plan(tickets, ready=ready, on=on, pr_refs=set(pr_refs), swept=set(swept), can_queue=can_queue, **limits)


def test_twelve_parked_tickets_give_five_picks_priority_high_first_then_oldest():
    tickets = [parked(100 + i, days=12 - i) for i in range(12)]  # 111 is the oldest, 100 the newest
    tickets[3] = parked(103, "priority: high", days=30)  # high but young
    tickets[9] = parked(109, "priority: high", days=20)
    moves = choose(tickets, most=5)
    assert [m.ticket.number for m in moves] == [109, 103, 111, 110, 108]
    assert len(moves) == 5 and not any(m.to_dilshan for m in moves)


def test_the_defaults_are_a_target_of_40_and_10_a_run():
    assert (READY_TARGET, MAX_PER_RUN) == (40, 10)


@pytest.mark.parametrize("ready, moved", [(12, 10), (35, 5), (39, 1), (40, 0), (55, 0)])
def test_one_run_moves_at_most_the_max_and_never_more_than_the_target_is_short_by(ready, moved):
    tickets = [parked(n, days=n) for n in range(1, 51)]  # 50 parked
    assert len(choose(tickets, ready=ready, target=40, most=10)) == moved


def test_a_smaller_target_stops_sooner():
    assert len(choose([parked(n) for n in range(1, 20)], ready=28, target=30)) == 2
    assert choose([parked(1)], ready=30, target=30) == []


@pytest.mark.parametrize("label", ["epic", "blocked", "waiting-on-dilshan", "on-hold"])
def test_held_labels_are_skipped(label):
    assert choose([parked(1, label), parked(2, days=1)]) == [Move(parked(2, days=1), False)]


def test_an_epic_title_an_open_pr_and_a_ticket_without_needs_info_are_skipped():
    plain = Ticket(number=4, title="Plain", body="", author="arvex-bot", labels=set(), milestone="v0.1.0")
    tickets = [parked(1, title="Epic: phase 3"), parked(2), plain, parked(3, days=1)]
    assert [m.ticket.number for m in choose(tickets, pr_refs={2})] == [3]


def test_one_the_top_up_would_never_queue_is_left_alone():
    assert [m.ticket.number for m in choose([parked(1), parked(2, days=1)], can_queue=lambda t: t.number != 1)] == [2]


def test_a_ticket_sent_back_once_goes_to_dilshan_even_if_it_could_be_queued():
    moves = choose([parked(1), parked(2, days=1)], swept={1})
    assert [(m.ticket.number, m.to_dilshan, m.adds) for m in moves] == [(1, True, "waiting-on-dilshan"),
                                                                        (2, False, "office-queue")]


def test_the_switch_off_moves_nothing():
    assert choose([parked(1)], on=False) == []


@pytest.mark.parametrize("ready", [READY_TARGET, READY_TARGET + 5])
def test_no_change_with_the_target_or_more_ready(ready):
    assert choose([parked(1)], ready=ready) == []
    assert choose([parked(1)], ready=READY_TARGET - 1) != []


@pytest.mark.parametrize("values, found", [
    ((), (40, True)), (("", " "), (40, True)), (("30",), (30, True)), ((" 25 ", "30"), (25, True)),
    (("", "30"), (30, True)),  # the repo variable blank: the .env's value
    (("abc", "30"), (40, False)), (("0",), (40, False)), (("-5",), (40, False)), (("2.5",), (40, False)),
    (("1e3",), (40, False)), (("50",), (50, True)), (("51",), (40, False)), (("100", "30"), (40, False)),
])
def test_a_setting_falls_back_to_its_default_when_bad(values, found):
    assert setting(*values, default=40, most=50) == found


@pytest.mark.parametrize("values, on", [((), True), (("",), True), (("true", "anything"), True),
                                        (("False ",), False), (("", "false"), False)])
def test_only_false_turns_it_off(values, on):
    assert switched_on(*values) is on


def test_only_the_offices_own_comment_counts_as_sent_back():
    office = {"user": {"login": "arvex-bot"}, "body": f"### office\n\nThis ticket {MARK}."}
    copied = {"user": {"login": "stranger"}, "body": office["body"]}
    assert was_swept([copied, office], {"arvex-bot"}) and not was_swept([copied], {"arvex-bot"})
    assert not was_swept([{"user": {"login": "arvex-bot"}, "body": "### office\n\nTopped up."}], {"arvex-bot"})


def test_the_comments_are_fixed_text_and_carry_the_mark():
    back = comment_text(Move(parked(1), False), 4, 30)
    to_him = comment_text(Move(parked(1), True), 4)
    assert back.startswith("### office") and MARK in back and "only 4 tickets were ready" in back
    assert "aims for 30" in back
    assert "stop clearing needs-info" in back and "waiting-on-dilshan" in to_him and MARK in to_him


def test_the_triage_sentence_no_longer_says_dilshan_must_answer():
    from scripts.triage_action import COMMENTS

    assert COMMENTS["needs-info"] == "Details are missing; the office will fill them."


# -- the log

def stamp(minutes):
    return (NOW + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_a_failed_line_takes_back_its_move():
    text = "\n".join([log_line(stamp(0), "requeuing", 1, "One"), log_line(stamp(1), "requeuing", 2, "Two"),
                      log_line(stamp(2), "FAILED", 2, "(HTTP 403)"), log_line(stamp(3), "waiting", 3, "Three"),
                      "garbage line", "2026-13-99T00:00:00Z requeuing #9"])
    assert swept_numbers(text) == {1}
    assert moved_on(text, NOW.date(), timezone.utc) == (1, 1)


def test_only_todays_lines_count_in_local_time():
    text = "\n".join([log_line("2026-12-03T23:30:00Z", "requeuing", 1), log_line(stamp(0), "requeuing", 2)])
    assert moved_on(text, date(2026, 12, 4), timezone.utc) == (1, 0)
    assert moved_on(text, date(2026, 12, 4), timezone(timedelta(hours=5, minutes=30))) == (2, 0)


def test_a_title_cannot_write_a_second_line():
    line = log_line(stamp(0), "requeuing", 1, "Fix\n2026-12-04T10:00:00Z requeuing #99 fake")
    assert "\n" not in line and swept_numbers(line) == {1}


@pytest.mark.parametrize("text, said", [
    ("", "No needs-info tickets moved today."),
    (None, "I couldn't read the needs-info sweep's log."),
    ("2026-12-04T09:00:00Z requeuing #1 A", "1 needs-info ticket went back to the queue for a re-spec today."),
    ("2026-12-04T09:00:00Z requeuing #1 A\n2026-12-04T09:00:01Z requeuing #2 B\n"
     "2026-12-04T09:00:02Z waiting #3 C",
     "2 needs-info tickets went back to the queue for a re-spec today, and 1 now waits on you."),
])
def test_the_spoken_answer(text, said):
    assert moved_line(text, NOW) == said


def test_the_answer_ends_with_todays_last_ready_count_of_the_target():
    text = "\n".join([ready_line("2026-12-03T23:00:00Z", 3, 10),  # yesterday: never said
                      log_line(stamp(-60), "requeuing", 1, "A"), ready_line(stamp(-60), 12, 40),
                      ready_line(stamp(0), 22, 30), "2026-12-04T10:00:00Z ready 5 of"])  # cut short: skipped
    assert ready_on(text, NOW.date(), timezone.utc) == (22, 30)
    assert moved_line(text, NOW) == (
        "1 needs-info ticket went back to the queue for a re-spec today. 22 ready of target 30.")
    assert moved_line(ready_line(stamp(0), 41, 40), NOW) == "No needs-info tickets moved today. 41 ready of target 40."
    assert ready_on(ready_line("2026-12-03T23:00:00Z", 3, 10), NOW.date(), timezone.utc) is None

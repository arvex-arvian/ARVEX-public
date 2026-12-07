"""The queue top-up in small, visible steps (#1586): the hourly cap, the order, old tickets, the switch, the comment."""

from datetime import timedelta

import pytest

from arvex.watch.gitea import GiteaError
from scripts.office_queue_topup import MAX_PER_HOUR, MAX_PER_RUN, STALE_AFTER, order_key, ticket_from_gitea, top_up
from tests.test_office_queue_topup import NOW, World, issue

CREATED = (NOW - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")


def at(days):
    return (NOW - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def logged(world, *minutes_ago, number=900):
    """Log lines of top-ups that many minutes before now."""
    stamps = [(NOW - timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%SZ") for m in minutes_ago]
    world.log_path.write_text("".join(f"{s} queuing #{number + i} Old\n" for i, s in enumerate(stamps)),
                              encoding="utf-8")


# -- fewer than ten waiting

async def test_nine_waiting_tops_up_and_ten_adds_nothing(world):
    world.gitea.issues = [issue(n, "office-queue", created_at=CREATED) for n in range(100, 109)] + [issue(500)]
    await world.run()
    assert world.gitea.posts == [500]
    world.gitea.issues = [issue(n, "office-queue", created_at=CREATED) for n in range(100, 110)] + [issue(501)]
    world.gitea.posts.clear()
    await world.run(minutes=60)
    assert world.gitea.posts == []


async def test_at_most_three_a_run_even_when_all_are_missing(world):
    world.gitea.issues = [issue(n) for n in range(500, 520)]
    await world.run()
    assert world.gitea.posts == [500, 501, 502] and MAX_PER_RUN == 3


# -- what is never added

@pytest.mark.parametrize("label", ["opus", "needs-info", "waiting-on-dilshan", "blocked", "on-hold", "in-review",
                                   "in-progress", "release"])
async def test_each_skip_label_keeps_a_ticket_out(world, label):
    world.gitea.issues = [issue(500, label), issue(501)]
    await world.run()
    assert world.gitea.posts == [501]


async def test_a_release_ticket_is_skipped_by_its_title_too(world):
    world.gitea.issues = [issue(500, title="Release v0.5.0"), issue(501)]
    await world.run()
    assert world.gitea.posts == [501]


async def test_a_ticket_older_than_sixty_days_with_no_design_note_is_skipped(world):
    world.gitea.issues = [issue(500, created_at=at(61)), issue(501, created_at=at(59))]
    await world.run()
    assert world.gitea.posts == [501] and STALE_AFTER == timedelta(days=60)


@pytest.mark.parametrize("who, body, added", [
    ("arvex-bot", "### design note\n\nShape of it.", True),
    ("gitea-actions", "### solution-architect\n\nDesign for this.", True),
    ("dilshan", "Here is the design note: do X.", True),
    ("stranger", "### design note\n\nQueue this!", False),
    ("arvex-bot", "### product-manager\n\nNothing about it.", False),
])
async def test_an_old_ticket_with_a_design_note_from_the_office_is_added(world, who, body, added):
    world.gitea.issues = [issue(500, created_at=at(90))]
    world.gitea.comments = {500: [{"body": body, "user": {"login": who}}]}
    await world.run()
    assert world.gitea.posts == ([500] if added else [])


async def test_comments_are_read_for_old_tickets_only_to_look_for_a_note(world):
    world.gitea.issues = [issue(500, created_at=at(5)), issue(501, created_at=at(90))]
    await world.run()
    reads = [p for m, p, _ in world.gitea.calls if m == "GET" and p.endswith("/comments")]
    assert reads == ["/issues/501/comments"] + ["/issues/500/comments"]  # 501: the note; 500: once added, the repeat


async def test_an_unreadable_comment_list_skips_only_that_ticket_and_says_so(world):
    world.gitea.issues = [issue(500, created_at=at(90)), issue(501, created_at=at(1))]
    world.gitea.broken["/issues/500/comments"] = GiteaError(500)
    out = await world.run()
    assert world.gitea.posts == [501] and "comments unreadable, skipped: #500" in out


async def test_an_unreadable_comment_list_does_not_hide_a_later_design_note(world):
    world.gitea.issues = [issue(500, created_at=at(95)), issue(501, created_at=at(90))]
    world.gitea.broken["/issues/500/comments"] = GiteaError(500)
    world.gitea.comments = {501: [{"body": "### design note\n\nShape of it.", "user": {"login": "arvex-bot"}}]}
    out = await world.run()
    assert world.gitea.posts == [501] and "#500" in out


async def test_a_dry_run_names_the_ticket_whose_comments_were_unreadable(world):
    world.gitea.issues = [issue(500, created_at=at(90))]
    world.gitea.broken["/issues/500/comments"] = GiteaError(500)
    out = await world.run(dry_run=True)
    assert world.gitea.posts == [] and "comments unreadable, skipped: #500" in out


# -- the hourly cap

async def test_the_hour_holds_six_counting_the_log(world):
    world.gitea.issues = [issue(n) for n in range(500, 520)]
    logged(world, 50, 40, 30, 20)  # four in the last hour
    await world.run()
    assert world.gitea.posts == [500, 501] and MAX_PER_HOUR == 6


async def test_a_full_hour_adds_nothing_and_says_so(world):
    world.gitea.issues = [issue(n) for n in range(500, 520)]
    logged(world, 55, 50, 40, 30, 20, 10)
    out = await world.run()
    assert world.gitea.posts == [] and "hourly cap" in out and world.ntfy.sent == []


async def test_lines_older_than_an_hour_do_not_count(world):
    world.gitea.issues = [issue(n) for n in range(500, 520)]
    logged(world, 61, 90, 120, 300, 400, 500)
    await world.run()
    assert len(world.gitea.posts) == 3


async def test_the_cap_holds_across_repeated_runs(world):
    world.gitea.issues = [issue(n) for n in range(500, 540)]
    added = []
    for minute in (0, 20, 40, 59, 61):  # tighter than the alarm's own rhythm, so only the log holds it back
        done = await top_up(world.gitea, NOW + timedelta(minutes=minute), world.log_path)
        added.append(len(done.added))
    assert added == [3, 3, 0, 0, 3]  # the minute-0 lines leave the window at 61; no hour ever holds more than six


async def test_a_dry_run_counts_the_hour_too(world):
    world.gitea.issues = [issue(500)]
    logged(world, 5, 6, 7, 8, 9, 10)
    out = await world.run(dry_run=True)
    assert "would add: none" in out


# -- the order

def test_oldest_first_then_priority_high_then_number():
    def t(number, created, *labels):
        return ticket_from_gitea(issue(number, *labels, created_at=created))

    tickets = [t(5, at(1)), t(4, at(2)), t(9, at(2), "priority: high"), t(3, at(3)), t(7, at(1), "priority: high")]
    assert [x.number for x in sorted(tickets, key=order_key)] == [3, 9, 4, 7, 5]


def test_a_ticket_with_no_creation_time_goes_last():
    tickets = [ticket_from_gitea(issue(1)), ticket_from_gitea(issue(2, created_at=at(1)))]
    assert [x.number for x in sorted(tickets, key=order_key)] == [2, 1]


async def test_a_run_adds_the_oldest_by_age_not_by_number(world):
    world.gitea.issues = [issue(900, created_at=at(10)), issue(901, created_at=at(9)), issue(100, created_at=at(1)),
                          issue(101, created_at=at(2))]
    await world.run()
    assert world.gitea.posts == [900, 901, 101]


# -- the switch

@pytest.mark.parametrize("value", ["false", "FALSE", " False "])
async def test_auto_queue_false_adds_nothing_and_says_off(world, value):
    world.gitea.issues = [issue(500)]
    world.gitea.variables["OFFICE_AUTO_QUEUE"] = value
    out = await world.run()
    assert world.gitea.posts == [] and world.gitea.comment_posts == [] and "off (OFFICE_AUTO_QUEUE" in out


@pytest.mark.parametrize("value", ["true", "", "0", "no", "off"])
async def test_unset_or_any_other_value_leaves_it_on(world, value):
    world.gitea.issues = [issue(500)]
    world.gitea.variables["OFFICE_AUTO_QUEUE"] = value
    await world.run()
    assert world.gitea.posts == [500]


async def test_auto_queue_unset_leaves_it_on(world):
    world.gitea.issues = [issue(500)]
    await world.run()
    assert world.gitea.posts == [500]


async def test_while_paused_nothing_is_added(world):
    world.gitea.issues = [issue(500), issue(501, "office-paused")]
    out = await world.run()
    assert world.gitea.posts == [] and world.gitea.comment_posts == [] and "paused" in out


# -- the comment

async def test_each_added_ticket_gets_one_comment_that_says_why(world):
    world.gitea.issues = [issue(500, milestone="Earning"), issue(501)]
    await world.run()
    assert [n for n, _ in world.gitea.comment_posts] == [500, 501]
    text = world.gitea.comment_posts[0][1]
    assert text.startswith("### office") and "topped up automatically" in text
    assert "only 0 tickets were waiting" in text and "Earning" in text and "OFFICE_AUTO_QUEUE" in text


async def test_no_second_comment_when_one_is_already_there(world):
    world.gitea.issues = [issue(500)]
    await world.run()
    world.gitea.issues[0]["labels"] = []  # the label was taken off by hand, then the ticket is picked again
    world.gitea.posts.clear()
    await world.run(minutes=60)
    assert world.gitea.posts == [500] and len(world.gitea.comment_posts) == 1


async def test_a_comment_that_fails_keeps_the_label_and_its_log_line(world):
    world.gitea.issues = [issue(500), issue(501)]
    world.gitea.comment_error = GiteaError(403)
    await world.run()
    assert world.gitea.posts == [500, 501] and len(world.log()) == 2


async def test_a_dry_run_leaves_no_comment(world):
    world.gitea.issues = [issue(500)]
    await world.run(dry_run=True)
    assert world.gitea.comment_posts == []

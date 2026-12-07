"""#2274: the manager releases an in-review ticket with no open PR after an hour (no PR ever, a merged "Part of" PR,
or a PR closed unmerged), keeps holds and loops out, and counts the hour from the in-review label event."""

from datetime import timedelta

from scripts.office_manager import IN_PROGRESS, IN_REVIEW, stale_reviews

from ..test_office_manager import NOW, ticket

STAMP = "%Y-%m-%dT%H:%M:%SZ"


def label(kind, hours_ago, by="github-actions[bot]"):
    at = (NOW - timedelta(hours=hours_ago)).strftime(STAMP)
    return {"event": kind, "label": {"name": IN_REVIEW}, "actor": {"login": by}, "created_at": at}


def pr(number, body, *, merged=False, closed_h=3, opened_h=5, branch=""):
    closed = (NOW - timedelta(hours=closed_h)).strftime(STAMP)
    return {"number": number, "body": body, "headRefName": branch, "closedAt": closed,
            "createdAt": (NOW - timedelta(hours=opened_h)).strftime(STAMP), "mergedAt": closed if merged else None}


def run(issues, closed=(), open_prs=(), events=None, read=None):
    def events_of(number):
        if read is not None:
            read.append(number)
        return (events or {}).get(number, [label("labeled", 2)])

    out, loops = stale_reviews(issues, open_prs=list(open_prs), closed_prs=list(closed), now=NOW, events_of=events_of)
    return [(r.ticket.number, r.reason) for r in out], [t.number for t in loops]


def in_review(number=7, labels=(), age=timedelta(minutes=10)):
    return ticket(number, labels=(IN_REVIEW, *labels), age=age)


def test_the_three_cases_are_released_with_their_reason():
    assert run([in_review()]) == ([(7, "no open PR, and none among the newest 200 closed ones")], [])
    assert run([in_review()], [pr(70, "Part of #7", merged=True)]) == ([(7, "no open PR; last PR #70 merged")], [])
    assert run([in_review()], [pr(70, "Closes #7")]) == ([(7, "no open PR; last PR #70 closed without merging")], [])
    # The office branch names the ticket too, and the newest PR decides.
    both = [pr(70, "Closes #7"), pr(71, "", merged=True, branch="office/issue-7")]
    assert run([in_review()], both) == ([(7, "no open PR; last PR #71 merged")], [])


def test_a_ticket_a_merged_pr_closes_is_left_to_finished():
    assert run([in_review()], [pr(70, "Closes #7", merged=True)]) == ([], [])


def test_an_open_pr_holds_the_ticket():
    for open_pr in ({"number": 80, "body": "Part of #7"}, {"number": 80, "body": "", "headRefName": "office/issue-7"}):
        assert run([in_review()], [pr(70, "Part of #7", merged=True)], open_prs=[open_pr]) == ([], [])


def test_holds_and_tickets_not_in_review_are_skipped_without_reading_events():
    read = []
    for hold in ("blocked", "needs-info", "epic", "wontfix", IN_PROGRESS, "waiting-on-dilshan"):
        assert run([in_review(labels=(hold,))], read=read) == ([], []), hold
    assert run([ticket(7)], read=read) == ([], [])
    assert read == []


def test_the_replaced_check_from_1578_still_holds():
    assert run([in_review()], [pr(70, "Closes #7"), pr(71, "Replaces #70, Closes #8")]) == ([], [])
    assert run([in_review()], [pr(70, "Closes #7")], open_prs=[{"number": 72, "body": "supersedes PR #70"}]) == ([], [])
    # Only the newest PR is asked: #71 replaced #70, then closed unmerged itself, so the ticket goes back.
    newer = [pr(70, "Closes #7"), pr(71, "Replaces #70, Closes #7")]
    assert run([in_review()], newer) == ([(7, "no open PR; last PR #71 closed without merging")], [])


def test_a_pr_closed_unmerged_within_the_hour_waits():
    # A merged "Part of" PR no longer waits (#2274 part 2): test_release_merged_2274.py.
    assert run([in_review()], [pr(70, "Closes #7", closed_h=0.5)]) == ([], [])


def test_the_hour_counts_from_the_label_event():
    old_update = timedelta(hours=3)
    assert run([in_review(age=old_update)], events={7: [label("labeled", 0.5)]}) == ([], [])
    # The newest add counts: in-review came off and went on again 20 minutes ago.
    again = [label("labeled", 5), label("unlabeled", 4), label("labeled", 1 / 3)]
    assert run([in_review(age=old_update)], events={7: again}) == ([], [])
    released, _ = run([in_review(age=timedelta(minutes=10))], events={7: [label("labeled", 2)]})
    assert [n for n, _ in released] == [7]  # a fresh comment does not hold it


def test_with_no_label_event_the_hour_counts_from_updated_at():
    released, _ = run([in_review(age=timedelta(hours=2))], events={7: []})
    assert [n for n, _ in released] == [7]
    assert run([in_review(age=timedelta(minutes=30))], events={7: []}) == ([], [])
    unknown = in_review()
    unknown.updated_at = None
    assert run([unknown], events={7: []}) == ([], [])


def test_an_odd_time_only_skips_its_own_ticket():
    odd = [{"event": "labeled", "label": {"name": IN_REVIEW}, "created_at": "yesterday"}]
    odd_pr = {**pr(70, "Closes #7"), "closedAt": "not a time"}
    released, _ = run([in_review(7), in_review(8)], [odd_pr], events={7: odd})
    assert [n for n, _ in released] == [8]  # #7 falls back to its updatedAt, 10 minutes ago


def test_a_ticket_released_twice_with_no_new_pr_loops_instead():
    twice = [label("labeled", 9), label("unlabeled", 8), label("labeled", 7), label("unlabeled", 6),
             label("labeled", 2)]
    assert run([in_review()], events={7: twice}) == ([], [7])
    merged = pr(70, "Part of #7", merged=True, opened_h=10)
    assert run([in_review()], [merged], events={7: twice}) == ([], [7])
    # A new PR since those releases starts the count again.
    newer = pr(71, "Part of #7", merged=True, opened_h=5)
    released, loops = run([in_review()], [merged, newer], events={7: twice})
    assert [n for n, _ in released] == [7] and loops == []
    # Dilshan taking the label off by hand to re-run it is no loop: only the office's removals count.
    by_hand = [label("labeled", 9), label("unlabeled", 8, by="dilshan"), label("labeled", 7),
               label("unlabeled", 6, by="dilshan"), label("labeled", 2)]
    released, loops = run([in_review()], events={7: by_hand})
    assert [n for n, _ in released] == [7] and loops == []
    # Released once: released again.
    once = [label("labeled", 7), label("unlabeled", 6), label("labeled", 2)]
    released, loops = run([in_review()], events={7: once})
    assert [n for n, _ in released] == [7] and loops == []

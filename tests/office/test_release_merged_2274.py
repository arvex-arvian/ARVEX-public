"""#2274 part 2: a ticket whose newest PR merged as "Part of #N" goes back to the queue in the round that sees the
merge, with no hour of grace; a PR closed unmerged keeps the hour. The plan no longer notes released, looping or
held tickets as "in-review but has no open PR"."""

from scripts.office_manager import IN_REVIEW, RELEASE_HOLDS

from ..test_office_manager import gh_issue, manager_dry_run
from .test_release_2274 import in_review, label, pr, run

JUST_MERGED = pr(70, "Part of #7", merged=True, closed_h=0.1, opened_h=1)
NOTE = "is in-review but has no open PR"


def test_a_part_of_pr_merged_minutes_ago_releases_the_ticket_at_once():
    fresh = {7: [label("labeled", 0.1)]}  # in-review only just went on too
    assert run([in_review()], [JUST_MERGED], events=fresh) == ([(7, "no open PR; last PR #70 merged")], [])
    # Also when the label event is missing and the ticket was updated a minute ago.
    assert run([in_review()], [JUST_MERGED], events={7: []}) == ([(7, "no open PR; last PR #70 merged")], [])


def test_a_pr_closed_unmerged_keeps_the_hour_and_the_replaced_check():
    closed = pr(70, "Part of #7", closed_h=0.1, opened_h=1)
    assert run([in_review()], [closed], events={7: [label("labeled", 2)]}) == ([], [])
    replaced = [pr(70, "Closes #7"), pr(71, "Replaces #70, Closes #8", merged=True, closed_h=0.1)]
    assert run([in_review()], replaced) == ([], [])


def test_a_just_merged_ticket_still_waits_for_an_open_pr_a_hold_or_finished():
    assert run([in_review()], [JUST_MERGED], open_prs=[{"number": 71, "body": "Part of #7"}]) == ([], [])
    for hold in sorted(RELEASE_HOLDS):
        assert run([in_review(labels=(hold,))], [JUST_MERGED]) == ([], []), hold
    closes = pr(70, "Closes #7", merged=True, closed_h=0.1)
    assert run([in_review()], [closes]) == ([], [])  # finished() closes it


def test_the_loop_guard_holds_an_immediate_release_too():
    # Released twice by the office since #70 opened 5 hours ago, and #70 merged just now: it loops, not released.
    twice = [label("labeled", 4), label("unlabeled", 3.5), label("labeled", 3), label("unlabeled", 2.5),
             label("labeled", 0.1)]
    merged = pr(70, "Part of #7", merged=True, closed_h=0.1, opened_h=5)
    assert run([in_review()], [merged], events={7: twice}) == ([], [7])
    # A new merged PR since those releases starts the count again, and it goes back at once.
    newer = pr(71, "Part of #7", merged=True, closed_h=0.1, opened_h=1)
    released, loops = run([in_review()], [merged, newer], events={7: twice})
    assert released == [(7, "no open PR; last PR #71 merged")] and loops == []


def test_the_manager_releases_and_starts_a_just_merged_ticket_in_the_same_round(monkeypatch, capsys):
    calls = []
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(7, {IN_REVIEW})], closed_prs=[JUST_MERGED],
                             dry=False, calls=calls, events={7: [label("labeled", 0.1)]})
    assert "Released: #7 Ticket 7 (no open PR; last PR #70 merged)" in out and "Start: #7" in out
    assert len([c for c in calls if c[:2] == ("issue", "comment")]) == 1
    assert not [c for c in calls if c[:2] == ("issue", "close")]


def test_forty_stale_tickets_give_no_in_review_notes(monkeypatch, capsys):
    twice = [label("labeled", 9), label("unlabeled", 8), label("labeled", 7), label("unlabeled", 6),
             label("labeled", 2)]
    merged = [pr(100 + n, f"Part of #{n}", merged=True, closed_h=0.1, opened_h=10) for n in range(1, 21)]
    issues = [gh_issue(n, {IN_REVIEW}) for n in range(1, 41)]  # 1-20 just merged, 21-40 loop
    events = {n: [label("labeled", 2)] for n in range(1, 21)} | {n: twice for n in range(21, 41)}
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=issues, closed_prs=merged, events=events)
    assert out.count("Released: #") == 20 and out.count("Looping: #") == 20
    assert NOTE not in out


def test_only_tickets_inside_the_grace_hour_get_the_note(monkeypatch, capsys):
    held = gh_issue(8, {IN_REVIEW, "needs-info"})
    grace = pr(70, "Closes #7", closed_h=0.2)
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(7, {IN_REVIEW}), held], closed_prs=[grace],
                             events={7: [label("labeled", 2)]})
    assert f"#7 {NOTE}; released after the grace hour." in out and f"#8 {NOTE}" not in out

"""#2274, the whole manager run: a "Part of" ticket whose PR merged goes back to the queue with one comment, and a
ticket released twice with no new PR is named once on the health page instead of being released again."""

import json

from scripts.office_health_work import looping_tickets
from scripts.office_manager import IN_REVIEW, QUEUE

from ..test_office_manager import gh_issue, manager_dry_run
from .test_release_2274 import label, pr

PART_OF = [pr(70, "Part of #7", merged=True)]


def test_a_part_of_ticket_whose_pr_merged_goes_back_to_the_queue_once(monkeypatch, capsys):
    calls = []
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(7, {IN_REVIEW})], closed_prs=PART_OF,
                             dry=False, calls=calls, events={7: [label("labeled", 2)]})
    assert "Released: #7 Ticket 7 (no open PR; last PR #70 merged)" in out and "Start: #7" in out
    assert "#7 is in-review but has no open PR" not in out  # the plan note is gone for a released ticket
    edits = [c for c in calls if c[:3] == ("issue", "edit", "7") and IN_REVIEW in c]
    assert edits and "--add-label" not in edits[0] and QUEUE not in edits[0]  # only in-review comes off
    comments = [c for c in calls if c[:2] == ("issue", "comment")]
    assert len(comments) == 1 and "no open PR; last PR #70 merged" in comments[0][-1]
    assert comments[0][-1].startswith("### engineering-manager")
    assert not [c for c in calls if c[:2] == ("issue", "close")]  # a "Part of" ticket is never closed
    # The next round sees the label gone: no second comment.
    calls.clear()
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(7, {QUEUE})], closed_prs=PART_OF,
                             dry=False, calls=calls)
    assert "Released" not in out and not [c for c in calls if c[:2] == ("issue", "comment")]


def test_office_queue_is_kept_not_added_twice(monkeypatch, capsys):
    calls = []
    manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(7, {IN_REVIEW, QUEUE})], closed_prs=PART_OF,
                    dry=False, calls=calls, events={7: [label("labeled", 2)]})
    edit = next(c for c in calls if c[:3] == ("issue", "edit", "7") and IN_REVIEW in c)
    assert "--add-label" not in edit and QUEUE not in edit


def office_bug(labels):
    return {**gh_issue(7, labels), "title": "Bug: ticket 7", "author": {"login": "github-actions[bot]"}}


def test_a_released_office_ticket_with_an_outside_comment_is_not_built(monkeypatch, capsys):
    """Review of #2282: the release must not add office-queue, which would skip the outside-text check."""
    from scripts import office_manager

    calls = []
    manager_dry_run(monkeypatch, capsys, open_issues=[office_bug({IN_REVIEW, "bug"})], closed_prs=PART_OF,
                    dry=False, calls=calls, events={7: [label("labeled", 2)]})
    edit = next(c for c in calls if c[:3] == ("issue", "edit", "7") and IN_REVIEW in c)
    after = {"bug"} | {edit[i + 1] for i, a in enumerate(edit) if a == "--add-label"}  # its labels next round
    for who, starts in (({"stranger"}, False), ({"github-actions[bot]"}, True)):
        monkeypatch.setattr(office_manager, "issue_commenters", lambda repo, n, who=who: set(who))
        monkeypatch.setattr(office_manager, "issue_touched", lambda repo, n: False)
        out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[office_bug(after)], closed_prs=PART_OF)
        assert ("Start: #7" in out) is starts, who


def test_a_ticket_released_twice_is_named_once_on_the_health_page(monkeypatch, capsys, tmp_path):
    calls = []
    twice = [label("labeled", 9), label("unlabeled", 8), label("labeled", 7), label("unlabeled", 6),
             label("labeled", 2)]
    plan_file = tmp_path / "plan.json"
    out, _ = manager_dry_run(monkeypatch, capsys, open_issues=[gh_issue(7, {IN_REVIEW})], dry=False, calls=calls,
                             events={7: twice}, plan_file=plan_file)
    assert "Released" not in out and out.count("Looping: #7 Ticket 7") == 1
    assert not [c for c in calls if c[:2] in (("issue", "edit"), ("issue", "comment"))]
    plan = json.loads(plan_file.read_text(encoding="utf-8"))
    assert plan["looping"] == [{"number": 7, "title": "Ticket 7"}]
    lines = looping_tickets(plan)
    assert len(lines) == 1 and lines[0].startswith("Looping: #7 Ticket 7 was released from review twice")


def test_the_health_page_reads_an_old_or_odd_plan_safely():
    assert looping_tickets(None) == [] and looping_tickets({}) == []
    assert looping_tickets({"looping": "x"}) == [] and looping_tickets({"looping": [5, {"title": "no number"}]}) == []

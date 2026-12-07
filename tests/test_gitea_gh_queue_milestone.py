"""#2275: `gh issue create` with office-queue never leaves a ticket without a milestone, and never works around
OFFICE_BOT_QUEUE_MILESTONES (Dilshan's limit on where the robot's label counts). Fake HTTP, no network."""

from __future__ import annotations

from tests.test_gitea_gh import FakeHttp, R, label, run

LABELS = [label("bug", 3), label("feature", 4), label("office-queue", 5), label("idea", 6)]
MILESTONES = [{"id": 7, "title": "Office wiring"}, {"id": 8, "title": "v0.1.0"}, {"id": 9, "title": "Earning"}]
VARIABLE = ("GET", f"{R}/actions/variables/OFFICE_BOT_QUEUE_MILESTONES")


def gitea():
    return FakeHttp({("GET", f"{R}/labels"): LABELS, ("GET", f"{R}/milestones"): MILESTONES,
                     VARIABLE: {"data": "Earning, Office wiring"},
                     ("POST", f"{R}/issues"): {"number": 12, "html_url": "http://g/i/12"}})


def created(http):
    assert not http.sent(*VARIABLE)  # the shim never needs the robot's list
    return http.sent("POST", f"{R}/issues")[0][3]


def test_a_queued_bug_keeps_the_rules_milestone_even_where_the_robots_label_doesnt_count():
    # v0.1.0 isn't on the list: switching to Office wiring would let the robot start any ticket it queues
    http = gitea()
    assert run(["issue", "create", "--title", "Bug: x", "--body", "b", "--label", "bug,office-queue"], http) == 0
    assert created(http)["milestone"] == 8


def test_a_queued_ticket_no_rule_places_gets_office_wiring():
    # 30 Nov: #2263-#2265 were queued with no milestone, and the manager skipped them
    http = gitea()
    assert run(["issue", "create", "--title", "Just a thought", "--label", "office-queue"], http) == 0
    assert created(http)["milestone"] == 7


def test_a_parked_ticket_filed_with_office_queue_stays_without_a_milestone():
    http = gitea()
    assert run(["issue", "create", "--title", "Just a thought", "--label", "idea,office-queue"], http) == 0
    assert "milestone" not in created(http)


def test_a_ticket_without_office_queue_keeps_todays_milestone():
    http = gitea()
    assert run(["issue", "create", "--title", "Bug: x", "--label", "bug"], http) == 0
    assert created(http)["milestone"] == 8

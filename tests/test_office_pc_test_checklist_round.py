"""#2279: one test checklist round against a fake Gitea: publish, ticks, bug comments and the finish."""

import urllib.error

import pytest

from tests.office_pc_checklist_fakes import BODY, NOW, Gitea, build, checklist, pr, run, tc, ticket


@pytest.fixture
def logs(monkeypatch):
    out = []
    monkeypatch.setattr(tc, "log", out.append)
    return out


def test_one_checklist_with_a_box_per_merged_feature(logs):
    gitea, pushes = Gitea([pr(10, "Closes #7"), pr(12, "x")], {7: ticket(7, "phone")}), []
    st = run(gitea, {}, pushes=pushes)
    assert len(gitea.created) == 1 and gitea.created[0]["labels"] == [1]
    assert gitea.created[0]["title"].startswith("Test checklist 2026-12-01")
    body = gitea.created[0]["body"]
    assert "- [ ] **Ticket 7**: try: Say 'lights on' · where: phone · expect: the desk lamp turns on" in body
    assert build.parse(body) == {"f:#7": False, "pr:#12": False}
    assert st["open"] == 900 and st["total"] == 2 and pushes == ["2 of 2 left to test: #900"]


def test_nothing_merged_publishes_nothing(logs):
    gitea = Gitea()
    assert run(gitea, {}).get("open") is None and gitea.created == []


def test_never_twice_a_day_and_never_while_one_is_open(logs):
    gitea = Gitea([pr(10, "Closes #7")], {7: ticket(7)})
    run(gitea, {"last_published": NOW - 3600})
    assert gitea.created == []
    gitea.issues[50] = {"number": 50, "state": "open", "title": "Test checklist 2026-11-30", "body": ""}
    run(gitea, {"open": 50, "last_published": NOW - 3 * 86400})
    assert gitea.created == []  # merged work waits for the next one


def test_a_tick_closes_its_tickets_once_with_a_comment(logs):
    gitea = Gitea(issues={7: ticket(7), 8: ticket(8)})
    st = checklist(gitea, BODY.replace("- [ ] **A**", "- [x] **A**"))
    run(gitea, st)
    assert gitea.patched == [7] and gitea.issues[8]["state"] == "open"
    assert gitea.posted[0][0] == 7 and gitea.posted[0][1].startswith("Tested by Dilshan (test checklist #50)")
    run(gitea, st)
    assert gitea.patched == [7] and st["left"] == 1  # done once only


def test_an_epic_stays_open_and_a_failed_close_is_tried_before_it_finishes(logs):
    gitea = Gitea(issues={7: ticket(7, labels=["epic"]), 8: ticket(8)})
    st = checklist(gitea, BODY.replace("- [ ]", "- [x]"))
    fail = ["PATCH /issues/8"]

    def flaky(method, path, body=None):
        if f"{method} {path}" in fail:
            fail.clear()
            raise OSError("timed out")
        return gitea(method, path, body)

    tc.poll(flaky, st)
    assert gitea.issues[7]["state"] == "open" and st["final"] == ["f:#7"]
    assert gitea.issues[50]["state"] == "open" and st["open"] == 50  # every box ticked, but #8 isn't closed yet
    tc.poll(flaky, st)
    assert gitea.issues[8]["state"] == "closed" and gitea.issues[50]["state"] == "closed" and "open" not in st


def test_his_comment_becomes_a_bug_ticket_once_and_a_bots_never(logs):
    gitea = Gitea(issues={7: ticket(7), 8: ticket(8)}, comments={50: [
        {"id": 1, "user": {"login": "arvex-bot"}, "body": "### qa-tester\nnot his"},
        {"id": 2, "user": {"login": "Dilshan"}, "body": "The lamp stays off\nwhen I say lights on"}]})
    st = checklist(gitea, BODY)
    run(gitea, st)
    run(gitea, st)
    bugs = [c for c in gitea.created if c["title"].startswith("Bug:")]
    assert len(bugs) == 1 and bugs[0]["labels"] == [2] and "test checklist #50" in bugs[0]["title"]
    assert "From #50" in bugs[0]["body"] and "> The lamp stays off" in bugs[0]["body"]


def test_a_bots_confirmed_does_not_finish_it(logs):
    gitea = Gitea(issues={7: ticket(7), 8: ticket(8)},
                  comments={50: [{"id": 4, "user": {"login": "arvex-bot"}, "body": "confirmed"}]})
    st = checklist(gitea, BODY)
    run(gitea, st)
    assert gitea.issues[50]["state"] == "open" and st["open"] == 50


@pytest.mark.parametrize("how", ["confirmed", "all ticked"])
def test_confirmed_or_every_box_ticked_closes_it_and_the_reminders_stop(logs, how):
    gitea = Gitea(issues={7: ticket(7), 8: ticket(8)},
                  comments={50: [{"id": 3, "user": {"login": "dilshan"}, "body": "Confirmed."}]} if how == "confirmed"
                  else {})
    st = checklist(gitea, BODY if how == "confirmed" else BODY.replace("- [ ]", "- [x]"))
    pushes = []
    run(gitea, st, pushes=pushes)
    assert gitea.issues[50]["state"] == "closed" and "open" not in st and pushes == []


def test_a_tick_on_a_part_of_line_comments_but_leaves_the_ticket_open(logs):
    gitea = Gitea(issues={7: ticket(7), 8: ticket(8)})
    body = build.render([build.fill(build.Feature("p:#7", prs=[10], title="A"), None),
                         build.fill(build.Feature("f:#8", prs=[11], title="B"), None)], "1 Dec")
    st = checklist(gitea, body.replace("- [ ] **A**", "- [x] **A**"))
    run(gitea, st)
    assert gitea.issues[7]["state"] == "open" and gitea.patched == [] and st["final"] == ["p:#7"]
    assert [n for n, _ in gitea.posted] == [7] and "Left open" in gitea.posted[0][1]
    run(gitea, st)
    assert len(gitea.posted) == 1  # once only


def test_every_box_ticked_closes_it_even_when_the_owner_read_fails(logs):
    real = Gitea(issues={7: ticket(7), 8: ticket(8)})
    st = checklist(real, BODY.replace("- [ ]", "- [x]"))

    def gitea(method, path, body=None):
        if path.startswith("/actions/variables"):
            raise urllib.error.HTTPError(path, 403, "Forbidden", None, None)
        return real(method, path, body)

    run(gitea, st)
    assert real.issues[50]["state"] == "closed" and "open" not in st
    assert any("comments unread (HTTPError)" in x for x in logs)


def test_a_line_added_to_the_issue_later_closes_nothing(logs):
    gitea = Gitea(issues={7: ticket(7), 8: ticket(8), 123: ticket(123)})
    st = checklist(gitea, BODY)
    st["keys"] = ["f:#7", "f:#8"]
    gitea.issues[50]["body"] = BODY + "\n- [x] **Sneaky**: x <!-- f:#123 prs: -->"
    run(gitea, st)
    assert gitea.issues[123]["state"] == "open" and gitea.patched == [] and st["total"] == 2

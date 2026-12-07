"""One ticket by voice: its open PR and the checks (#1720), with a fake Gitea."""

import asyncio

import pytest

from arvex.skills import SkillContext
from arvex.skills.office_ticket_info import OfficeTicketInfoSkill
from arvex.watch.gitea import GiteaError

from .office_ticket_info_helpers import CI, GATE, NOW, SHA, FakeGitea, ask, check, pr, ticket


@pytest.mark.parametrize("checks, said", [
    ([check(CI, "success")], "with green checks"),
    ([check(CI, "success"), check(GATE, "failure")], "with green checks"),  # the gate isn't a test
    ([check(CI, "failure"), check(GATE, "success")], "with red checks"),
    ([check(CI, "error")], "with red checks"),
    ([check(CI, "pending")], "with checks still running"),
    ([check(GATE, "success")], "with checks still running"),  # no CI result yet
    ([], "with checks still running"),
    ([check(CI, "failure", 1), check(CI, "success", 2)], "with green checks"),  # the newest result counts
    ([check(CI, "success", 1), check(CI, "failure", 2)], "with red checks"),
])
async def test_an_open_pr_and_its_checks(checks, said):
    gitea = FakeGitea(ticket(1702, "in-progress"), [pr()], checks)
    assert await ask(gitea) == f"Ticket 1702: Voice tickets. It's being built, and PR 1745 is open {said}."
    assert [c[1] for c in gitea.calls] == ["/issues/1702", "/pulls", f"/commits/{SHA}/status"]  # three GETs
    assert {c[0] for c in gitea.calls} == {"GET"}


async def test_an_open_pr_makes_it_in_review():
    line = await ask(FakeGitea(ticket(1702, "office-queue"), [pr()]))
    assert line == "Ticket 1702: Voice tickets. It's in review, and PR 1745 is open with green checks."


async def test_the_branch_wins_over_a_title_and_the_newest_pr_wins():
    prs = [pr(1800, "feature/x", "Follow-up to #1702"), pr(1700), pr(1750)]
    line = await ask(FakeGitea(ticket(1702), prs))
    assert "PR 1750 is open" in line


async def test_a_title_names_the_ticket_only_by_its_whole_number():
    assert "PR" not in await ask(FakeGitea(ticket(1702), [pr(1800, "x", "Fix #17020")]))
    assert "PR 1800 is open" in await ask(FakeGitea(ticket(1702), [pr(1800, "x", "Fix #1702 for good")]))


async def test_no_pr_for_this_ticket():
    gitea = FakeGitea(ticket(1702, "in-progress"), [pr(1800, "office/issue-9", "Other")])
    assert await ask(gitea) == "Ticket 1702: Voice tickets. It's being built."
    assert len(gitea.calls) == 2


async def test_the_pr_search_reads_one_page_of_fifty():
    gitea = FakeGitea(ticket(1702))
    await ask(gitea)
    assert gitea.calls[1] == ("GET", "/pulls", {"state": "open", "limit": 50, "page": 1})


@pytest.mark.parametrize("sha", ["../..", "", None, "XYZ1234", "abc", "abc1234/../x"])
async def test_an_odd_commit_id_is_never_put_in_a_path(sha):
    gitea = FakeGitea(ticket(1702), [pr(sha=sha)])
    line = await ask(gitea)
    assert line.endswith("PR 1745 is open, but I couldn't read its checks.")
    assert not any(c[1].startswith("/commits/") for c in gitea.calls)


async def test_checks_that_cant_be_read_still_give_the_stage():
    gitea = FakeGitea(ticket(1702, "in-progress"), [pr()])
    gitea.fail["/commits/"] = GiteaError(500)
    assert await ask(gitea) == ("Ticket 1702: Voice tickets. It's being built, and PR 1745 is open, "
                                "but I couldn't read its checks.")


async def test_a_pr_list_that_cant_be_read_still_gives_the_stage():
    gitea = FakeGitea(ticket(1702, "office-queue"))
    gitea.fail["/pulls"] = GiteaError(None)
    assert await ask(gitea) == "Ticket 1702: Voice tickets. It's queued."


async def test_slow_checks_keep_to_the_budget():
    clock = [0.0]

    class Slow(FakeGitea):
        async def call(self, method, path, params=None, body=None):
            if path.startswith("/commits/"):
                await asyncio.sleep(30)
            clock[0] += 0.8  # the first two reads use up the budget
            return await super().call(method, path, params, body)

    skill = OfficeTicketInfoSkill(Slow(ticket(1702, "in-progress"), [pr()]), now=lambda: NOW, clock=lambda: clock[0])
    line = await asyncio.wait_for(skill.run(SkillContext(), 1702), 5)
    assert line.endswith("PR 1745 is open, but I couldn't read its checks.")


async def test_checks_still_read_when_slow_earlier_reads_used_the_budget():
    """#2209: the ticket and PR-list reads took the whole budget, but the checks read gets its own short floor."""
    clock = [0.0]

    class SlowStart(FakeGitea):
        async def call(self, method, path, params=None, body=None):
            if not path.startswith("/commits/"):
                clock[0] += 1.0  # two reads: 2.0 s, past the 1.5 s budget
            return await super().call(method, path, params, body)

    gitea = SlowStart(ticket(1702, "in-progress"), [pr()])
    skill = OfficeTicketInfoSkill(gitea, now=lambda: NOW, clock=lambda: clock[0])
    line = await asyncio.wait_for(skill.run(SkillContext(), 1702), 5)
    assert line.endswith("PR 1745 is open with green checks.")
    assert gitea.calls[-1][1] == f"/commits/{SHA}/status"  # the checks were really read, not skipped

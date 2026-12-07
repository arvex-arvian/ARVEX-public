"""One ticket by voice, "what is ticket 1702?" (#1720): phrases, stages, errors. Fake Gitea, no real calls."""

import asyncio
import logging

import pytest

from arvex import commands
from arvex.skills import SkillContext, discover, find_skill, load_skills
from arvex.skills.office_control import NOT_SET_UP, UNREACHABLE
from arvex.skills.office_ticket_info import IS_A_PR, NOT_FOUND, OfficeTicketInfoSkill
from arvex.skills.office_tickets import BAD_TOKEN
from arvex.tools import Tier
from arvex.watch.gitea import GiteaError

from .office_ticket_info_helpers import FakeGitea, ask, make, ticket

PHRASES = [
    ("what is ticket 1702", 1702), ("What's ticket 1702?", 1702), ("where is ticket 1702", 1702),
    ("Where's ticket 1702?", 1702), ("status of ticket 1702", 1702), ("tell me about ticket 1702", 1702),
    ("what is issue 1702", 1702), ("what's issue 1702", 1702), ("tell me about issue 1702", 1702),
    ("ARVEX, what is ticket number 1702?", 1702), ("hey arvex where's ticket #1702 please", 1702),
    ("what is the status of ticket 1702", 1702), ("what is ticket 1,702", 1702), ("what's ticket 7", 7),
]


def test_discovered_and_safe():
    assert OfficeTicketInfoSkill in discover()
    skill = OfficeTicketInfoSkill()
    assert skill.tier_for(1702) is Tier.SAFE and not skill.guest_ok


@pytest.mark.parametrize("text, number", PHRASES)
def test_phrases(text, number):
    assert OfficeTicketInfoSkill().match(text) == number


@pytest.mark.parametrize("text", [
    "what is ticket", "what is ticket 1,70", "what is ticket 1,7020", "what is ticket 1234567", "what is a ticket",
    "what is ticket 1702 about in the code", "what is seventeen oh two", "create a ticket: captions flicker",
    "open PRs", "what is PR 1745", "what is the weather", "how's the office",
])
def test_not_taken(text):
    assert OfficeTicketInfoSkill().match(text) is None


@pytest.mark.parametrize("text, number", PHRASES)
def test_no_other_skill_or_command_takes_it(text, number):
    for name in dir(commands):
        if name.endswith("_command"):
            assert not getattr(commands, name)(text), name
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and found[0].name == "office_ticket_info"


# --- the stages ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("labels, said", [
    (("office-queue",), "It's queued."),
    ((), "It's open and not queued."),
    (("in-progress",), "It's being built."),
    (("in-review",), "It's in review."),
    (("needs-info",), "It's waiting on you."),
    (("blocked", "in-progress"), "It's waiting on you."),
    (("office-queue", "in-progress"), "It's being built."),
])
async def test_each_open_stage(labels, said):
    line = await ask(FakeGitea(ticket(1702, *labels)))
    assert line == f"Ticket 1702: Voice tickets. {said}"


async def test_done_says_the_date():
    gitea = FakeGitea(ticket(1060, title="Old thing", state="closed", closed_at="2026-11-14T09:00:00Z"))
    assert await ask(gitea, "where's ticket 1060") == "Ticket 1060: Old thing. It's done, closed on 14 November."
    assert [c[1] for c in gitea.calls] == ["/issues/1060"]  # one read for a closed ticket


async def test_done_in_another_year_says_the_year():
    gitea = FakeGitea(ticket(5, state="closed", closed_at="2025-03-02T09:00:00+02:00"))
    assert (await ask(gitea, "what is ticket 5")).endswith("It's done, closed on 2 March 2025.")


async def test_done_without_a_date():
    gitea = FakeGitea(ticket(5, state="closed", closed_at=None))
    assert (await ask(gitea, "what is ticket 5")).endswith("It's done.")


async def test_a_long_title_is_cut_to_eight_words_and_a_secret_title_is_dropped(caplog):
    caplog.set_level(logging.DEBUG)
    gitea = FakeGitea(ticket(1702, title="one two three four five six seven eight nine ten"))
    assert (await ask(gitea)).startswith("Ticket 1702: one two three four five six seven eight. ")
    secret = "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789"
    line = await ask(FakeGitea(ticket(1702, title=f"Use {secret}")))
    assert line.startswith("Ticket 1702. ") and secret not in line
    assert "BODY TEXT" not in caplog.text and "Voice tickets" not in caplog.text and secret not in caplog.text


# --- what goes wrong -------------------------------------------------------------------------------------------


async def test_unknown_number():
    gitea = FakeGitea()
    gitea.fail["/issues/"] = GiteaError(404)
    assert await ask(gitea, "what's ticket 99999") == NOT_FOUND.format(n=99999) == "I can't find ticket 99999."


async def test_a_pr_number():
    gitea = FakeGitea(ticket(1745, pull_request={"merged": False}))
    assert await ask(gitea, "what is ticket 1745") == IS_A_PR.format(n=1745)
    assert len(gitea.calls) == 1


async def test_no_token():
    skill, ctx = OfficeTicketInfoSkill(), SkillContext()
    assert await skill.run(ctx, 1702) == NOT_SET_UP


async def test_setup_without_a_token_makes_no_client(monkeypatch):
    monkeypatch.delenv("ARVEX_GITEA_TOKEN", raising=False)
    skill = OfficeTicketInfoSkill()
    assert skill.setup(SkillContext()) is True and skill.client is None


async def test_setup_with_a_token_makes_a_short_client(monkeypatch):
    monkeypatch.setenv("ARVEX_GITEA_TOKEN", "t0ken")
    monkeypatch.setenv("ARVEX_GITEA_URL", "http://127.0.0.1:3000")
    skill = OfficeTicketInfoSkill()
    skill.setup(SkillContext())
    assert skill.client is not None and skill.client.timeout <= 2
    assert "t0ken" not in repr(skill.client)


@pytest.mark.parametrize("error, said", [
    (GiteaError(None), UNREACHABLE), (GiteaError(500), UNREACHABLE), (GiteaError(401), BAD_TOKEN),
    (GiteaError(403), BAD_TOKEN),
])
async def test_server_errors(error, said):
    gitea = FakeGitea()
    gitea.fail["/issues/"] = error
    assert await ask(gitea) == said


async def test_a_bad_reply_is_unreachable():
    assert await ask(FakeGitea(issue=["not", "a", "ticket"])) == UNREACHABLE


async def test_a_slow_server_is_unreachable_within_the_budget():
    class Slow(FakeGitea):
        async def call(self, method, path, params=None, body=None):
            await asyncio.sleep(30)

    skill, ctx = make(Slow())
    line = await asyncio.wait_for(skill.run(ctx, 1702), 5)
    assert line == UNREACHABLE

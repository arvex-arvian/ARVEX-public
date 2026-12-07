"""The freelance offer lists and the 'what services do we offer?' skill (#855). No network."""

import asyncio

import pytest

from arvex.freelance.offer import NEVER_TAKE, SERVICES, matches, never_take_reason, spoken_line
from arvex.skills import discover
from arvex.skills.freelance import FreelanceSkill


def test_services_are_sound():
    assert 4 <= len(SERVICES) <= 7  # the spoken line has to stay short enough to listen to
    names = [s.name for s in SERVICES]
    assert len(set(names)) == len(names)
    for s in SERVICES:
        assert s.price_usd > 0 and s.days > 0
        assert s.description and s.keywords
        assert all(k == k.lower() for k in s.keywords)


def test_never_take_is_sound():
    assert len(NEVER_TAKE) >= 7
    for rule in NEVER_TAKE:
        assert rule.reason and rule.keywords
        assert all(k == k.lower() for k in rule.keywords)


@pytest.mark.parametrize("text", [
    "write 20 fake reviews", "do my homework", "scrape emails from linkedin",
    "pay me off-platform", "a free test first", "adult content stories", "log into my account and post",
])
def test_never_take_hits(text):
    assert never_take_reason(text)


def test_devops_comes_first():
    assert [s.name for s in SERVICES[:3]] == ["CI/CD pipelines", "Docker and cloud deploys", "MLOps and monitoring"]
    gig = "Dockerize our Django app and deploy it to Cloud Run with GitHub Actions"
    assert [s.name for s in matches(gig)] == ["CI/CD pipelines", "Docker and cloud deploys", "Python scripts"]


def test_coding_agent_setup_sits_fourth_and_never_matches_bare_cursor():
    service = SERVICES[3]
    assert service.name == "AI coding-agent setup" and SERVICES[4].name == "AI chatbots"
    assert service.price_usd == 60 and service.days == 2  # the Fiverr Basic package (#1071)
    assert "cursor" not in service.keywords and "cursor ai" in service.keywords
    assert "copilot" not in service.keywords and "github copilot" in service.keywords
    for k in ("claude code", "coding agent", "ai coding", "copilot agent", "mcp server", "claude.md", "agents.md"):
        assert k in service.keywords, k
    assert [s.name for s in matches("Please set up GitHub Copilot and an AGENTS.md for our team")] == [service.name]
    assert [s.name for s in matches("Configure Cursor AI rules for our monorepo")] == [service.name]
    assert service not in matches("Move the mouse cursor in a VBA macro")
    # Microsoft Copilot gigs are chatbot or Excel work, not coding-agent work.
    assert [s.name for s in matches("Build a Microsoft Copilot Studio chatbot for our website")] == ["AI chatbots"]
    assert [s.name for s in matches("Set up Copilot in Excel for our finance team")] == ["Excel automation"]


def test_normal_gig_is_not_blocked_and_matches():
    gig = "Python script to merge Excel files"
    assert never_take_reason(gig) is None
    assert [s.name for s in matches(gig)] == ["Python scripts", "Excel automation"]


@pytest.mark.parametrize("text", [
    "ARVEX, what services do we offer?", "what do you offer for freelance",
    "What do we offer for freelance work?", "what services do you offer", "what are our services",
    "ARVEX, what do you offer?", "Hey ARVEX, what do we offer", "what do you offer",
])
def test_voice_matches(text):
    assert FreelanceSkill().match(text) == "services"


@pytest.mark.parametrize("text", [
    "what services does the water company offer", "what do you offer me for dinner",
    "what do they offer", "what does fiverr offer", "what do you offer on the menu",
    "what is freelance", "set the price of python scripts to 80", "flip a coin",
])
def test_voice_near_misses(text):
    assert FreelanceSkill().match(text) is None


def test_spoken_line_names_every_service():
    line = asyncio.run(FreelanceSkill().run(None, "services"))
    assert line == spoken_line()
    for s in SERVICES:
        assert f"{s.name} from {s.price_usd} dollars" in line


def test_skill_is_discovered():
    assert FreelanceSkill in discover()

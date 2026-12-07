"""Legiit by voice (#1083): the next service to publish, marking one live, and the kit it reads from.
tmp_path only; no network, microphone or API key."""

import asyncio
import json
import re

import pytest

from arvex.config import PROJECT_ROOT
from arvex.freelance import legiit
from arvex.skills import SkillContext, discover, run_skill
from arvex.skills import legiit as skill_module
from arvex.skills.legiit import LegiitSkill

KIT = PROJECT_ROOT / "dilshans-requests" / "earning" / "2026-10-29-legiit"


@pytest.fixture
def skill(tmp_path):
    return LegiitSkill(tmp_path / "earning" / "legiit.json")


def say(skill, text):
    request = skill.match(text)
    assert request is not None, text

    async def go():
        return [p async for p in run_skill(skill, SkillContext(), request)]

    [line] = asyncio.run(go())
    return line


def test_found_automatically():
    assert "LegiitSkill" in [c.__name__ for c in discover()]


# ---------------------------------------------------------------- matching


@pytest.mark.parametrize("text", [
    "ARVEX, which Legiit service is next?", "what's next on Legiit", "which legit service is next",
    "what Legiit service is up next", "next Legiit service", "which service is next on legiit",
])
def test_next_phrases(skill, text):
    assert skill.match(text) == ("next",)


@pytest.mark.parametrize("text, letter", [
    ("ARVEX, Legiit service C is live", "C"), ("legit service see is live", "C"),
    ("Legiit service B is published", "B"), ("mark Legiit service G as live", "G"), ("legiit service a is live", "A"),
])
def test_live_phrases(skill, text, letter):
    assert skill.match(text) == ("live", letter)


def test_not_live_phrase(skill):
    assert skill.match("Legiit service C isn't live") == ("not_live", "C")


@pytest.mark.parametrize("text", [
    "what's next", "is that legit", "which service is next", "the next Fiverr gig", "service C is live",
    "tell me about Legiit and what services they have",
])
def test_leaves_other_requests_alone(skill, text):
    assert skill.match(text) is None


def test_unknown_letter(skill):
    assert say(skill, "Legiit service H is live") == skill_module.SAID_UNKNOWN
    assert not skill.path.exists()


# ---------------------------------------------------------------- answers


def test_next_is_a_on_a_fresh_start(skill):
    assert say(skill, "which Legiit service is next?") == (
        "Next on Legiit is service A, CI/CD pipeline with GitHub Actions: day 1 of 7. The texts are in legiit-kit.md.")


def test_marking_live_saves_it_and_moves_next_on(skill):
    line = say(skill, "Legiit service A is live")
    assert line.startswith("Noted: Legiit service A is live.") and "service B" in line
    assert json.loads(skill.path.read_text(encoding="utf-8"))["live"] == ["A"]
    assert "service B, Docker and a cloud deploy: day 2" in say(skill, "what's next on Legiit")
    # a fresh skill (as after a restart) reads the same file
    assert "service B" in say(LegiitSkill(skill.path), "which Legiit service is next")


def test_out_of_order_publish_picks_the_earliest_left(skill):
    say(skill, "Legiit service C is live")
    assert "service A" in say(skill, "which Legiit service is next")
    say(skill, "Legiit service A is live")
    assert "service B" in say(skill, "which Legiit service is next")


def test_marking_twice_says_so_and_does_not_rewrite(skill):
    say(skill, "Legiit service A is live")
    before = skill.path.stat().st_mtime_ns
    assert say(skill, "Legiit service A is live").startswith("Legiit service A is already marked live.")
    assert skill.path.stat().st_mtime_ns == before


def test_all_seven_live(skill):
    for letter in "ABCDEF":
        say(skill, f"Legiit service {letter} is live")
    assert say(skill, "Legiit service G is live") == "Noted: Legiit service G is live. " + skill_module.SAID_ALL_LIVE
    assert say(skill, "which Legiit service is next?") == skill_module.SAID_ALL_LIVE


def test_take_back_a_mistake(skill):
    say(skill, "Legiit service A is live")
    assert say(skill, "Legiit service A isn't live") == "Okay, Legiit service A is no longer marked live."
    assert "service A" in say(skill, "which Legiit service is next")
    assert say(skill, "Legiit service B is not live") == "Legiit service B wasn't marked live."


def test_save_failure_is_said_and_nothing_changes(skill, monkeypatch):
    def broken(live, path):
        raise PermissionError("locked")

    monkeypatch.setattr(legiit, "save", broken)
    assert say(skill, "Legiit service A is live") == "I couldn't save that, sir, so Legiit service A stays as it was."
    assert "service A" in say(skill, "which Legiit service is next")


@pytest.mark.parametrize("content", ["not json", "[1, 2]", '{"live": "A"}', ""])
def test_broken_file_means_nothing_live(skill, content):
    skill.path.parent.mkdir(parents=True)
    skill.path.write_text(content, encoding="utf-8")
    assert "service A" in say(skill, "which Legiit service is next")


def test_unknown_letters_in_the_file_are_ignored(tmp_path):
    path = tmp_path / "legiit.json"
    path.write_text(json.dumps({"live": ["A", "Z", 3]}), encoding="utf-8")
    assert legiit.load(path) == {"A"}


# ---------------------------------------------------------------- the kit


def _sections() -> list[tuple[str, int, str, str]]:
    text = (KIT / "legiit-kit.md").read_text(encoding="utf-8")
    parts = re.split(r"^## Service ([A-G]) \(day (\d)\): (.+)$", text, flags=re.M)
    return [(parts[i], int(parts[i + 1]), parts[i + 2].strip(), parts[i + 3]) for i in range(1, len(parts), 4)]


def test_kit_matches_the_code():
    assert [(letter, day, name) for letter, day, name, _ in _sections()] == [
        (s.letter, s.day, s.name) for s in legiit.SERVICES]


@pytest.mark.parametrize("box", ["**Release day:**", "**Title**", "**Category:**", "**Tags:**", "**Description**",
                                 "**Packages**", "| Price (US$) |", "| Delivery |", "**FAQs**"])
def test_every_service_has_every_box(box):
    for letter, _, _, body in _sections():
        assert box in body, f"service {letter} has no {box}"


def test_kit_keeps_the_profile_rules():
    for name in ("README.md", "legiit-kit.md"):
        text = (KIT / name).read_text(encoding="utf-8").lower()
        for banned in ("claude", "chatgpt", "openai", "anthropic", "gemini", "github.com", "@"):
            assert banned not in text, f"{name} says {banned}"
    kit = (KIT / "legiit-kit.md").read_text(encoding="utf-8")
    assert "arvex" not in kit.lower()
    assert kit.count("I use AI tools") == 7

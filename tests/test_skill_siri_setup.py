"""'How do I set up Siri?' (#116): the three spoken steps, or how to turn phone access on. 'How do I set up my
shortcuts?' (#16): which Shortcuts and automations there are."""

import pytest

from arvex.skills import SkillContext, discover
from arvex.skills.siri_setup import PHONE_OFF, SHORTCUTS, SHORTCUTS_OFF, STEPS, SiriSetupSkill


def ready(monkeypatch, phone: str | None) -> SiriSetupSkill:
    if phone is None:
        monkeypatch.delenv("ARVEX_PHONE", raising=False)
    else:
        monkeypatch.setenv("ARVEX_PHONE", phone)
    skill = SiriSetupSkill()
    assert skill.setup(SkillContext()) is True
    return skill


@pytest.mark.parametrize("text", [
    "ARVEX, how do I set up Siri?", "set up Siri", "Siri shortcut", "setup siri", "how do I set up the Siri shortcut",
    "Hey ARVEX, can you help me set up Siri on my iPhone?", "install the Siri shortcut",
])
def test_it_hears_the_setup_questions(text):
    assert SiriSetupSkill().match(text) == "steps"


@pytest.mark.parametrize("text", [
    "what is Siri", "is Siri better than you", "set up my phone", "pair my phone", "tell Siri I said hi",
    "set up Siri to read my emails every morning",
])
def test_other_sentences_go_elsewhere(text):
    assert SiriSetupSkill().match(text) is None


async def test_with_the_phone_on_it_speaks_the_three_steps(monkeypatch):
    skill = ready(monkeypatch, "on")
    said = await skill.run(SkillContext(), "steps")
    assert said == STEPS
    for words in ("pair my phone", "Shortcut link", "iPhone guide", "token"):
        assert words in said


@pytest.mark.parametrize("phone", [None, "off"])
async def test_with_the_phone_off_it_says_how_to_turn_it_on(monkeypatch, phone):
    skill = ready(monkeypatch, phone)
    said = await skill.run(SkillContext(), "steps")
    assert said == PHONE_OFF and "ARVEX_PHONE=on" in said
    assert "token" not in said


@pytest.mark.parametrize("text", [
    "how do I set up my shortcuts?", "ARVEX, how do I set up automations", "set up my iPhone shortcuts",
    "how can I use my shortcuts", "help me set up my shortcuts and automations", "add phone shortcuts",
])
def test_it_hears_the_shortcuts_questions(text):
    assert SiriSetupSkill().match(text) == "shortcuts"


@pytest.mark.parametrize("text", [
    "how do I set up shortcuts", "how do I use the shortcuts", "set up my keyboard shortcuts",
    "how do I add desktop shortcuts", "what are my shortcuts", "use shortcuts to open Chrome",
])
def test_pc_shortcut_sentences_go_elsewhere(text):
    assert SiriSetupSkill().match(text) is None


async def test_with_the_phone_on_it_names_every_shortcut_and_automation(monkeypatch):
    skill = ready(monkeypatch, "on")
    said = await skill.run(SkillContext(), skill.match("how do I set up my shortcuts?"))
    assert said == SHORTCUTS
    for words in ("ARVEX,", "ARVEX context", "ARVEX status", "Run ARVEX PC action", "get home", "alarm stops",
                  "shortcuts readme"):
        assert words in said, words


@pytest.mark.parametrize("phone", [None, "off"])
async def test_shortcuts_with_the_phone_off_say_how_to_turn_it_on_and_ask_again(monkeypatch, phone):
    skill = ready(monkeypatch, phone)
    said = await skill.run(SkillContext(), skill.match("how do I set up my shortcuts?"))
    assert said == SHORTCUTS_OFF and "ARVEX_PHONE=on" in said
    assert "Siri" not in said and "shortcuts" in said


def test_it_is_found_automatically():
    assert SiriSetupSkill in discover()

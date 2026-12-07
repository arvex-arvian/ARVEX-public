"""Turn each brain source on or off, in settings and by voice (#963)."""

import asyncio
from types import SimpleNamespace

import pytest

from arvex import router, sources
from arvex.brain import Brain
from arvex.providers import FREE_CLOUD
from arvex.skills import SkillContext, discover
from arvex.skills.brain_sources import (
    LOCAL_FIRST,
    SAID_LAST_API,
    SAID_LAST_FREE,
    SAID_LF_FREE_OFF,
    SAID_LF_NO_KEY,
    SAID_LF_NO_LOCAL,
    SAID_LF_NOT_SAVED,
    SAID_LF_OFF,
    SAID_LF_OFF_NO_KEY,
    SAID_LF_ON,
    SAID_NO_KEY_STATUS,
    SAID_TOOL_ON,
    BrainSourcesSkill,
    SetBrainSourceTool,
    sources_command,
    status_line,
)
from arvex.sources import SourceSwitches
from arvex.usage import API, FREE, MAX

from .fakes import FakeClient
from .test_providers import FakeProvider


@pytest.mark.parametrize("text,expected", [
    ("ARVEX, stop using the API", (API, False)),
    ("don't use the API", (API, False)),
    ("turn the API off", (API, False)),
    ("start using the API again", (API, True)),
    ("use the Max plan", (MAX, True)),
    ("Stop using the Max plan.", (MAX, False)),
    ("turn off Claude Max", (MAX, False)),
    ("turn off free models", (FREE, False)),
    ("use free models again", (FREE, True)),
    ("which brains are on?", "status"),
    ("are you using the API", "status"),
])
def test_phrases(text, expected):
    assert sources_command(text) == expected


@pytest.mark.parametrize("text", ["turn on max volume", "what is an API?", "use the max", "",
                                  "use the API to check the weather", "use free models for this",
                                  "turn off the API key warning",
                                  "turn off the lights", "stop using the API and the Max plan",
                                  "can you explain how the API and the free models differ for a beginner please"])
def test_not_commands(text):
    assert sources_command(text) is None


def test_defaults_and_settings(tmp_path, monkeypatch):
    sw = SourceSwitches(tmp_path / "s.json")
    assert sw.on == {API: True, MAX: False, FREE: True}  # Max is off until the terms are checked
    monkeypatch.setenv("ARVEX_SOURCE_MAX", "true")
    monkeypatch.setenv("ARVEX_SOURCE_FREE", "off")
    assert SourceSwitches(tmp_path / "s.json").on == {API: True, MAX: True, FREE: False}


def test_spoken_choice_survives_a_restart_and_wins_over_the_setting(tmp_path, monkeypatch):
    path = tmp_path / "data" / "s.json"
    skill = BrainSourcesSkill(SourceSwitches(path))
    assert "Max plan" in skill.switch(MAX, True)
    monkeypatch.setenv("ARVEX_SOURCE_MAX", "false")
    assert SourceSwitches(path).is_on(MAX)


def test_corrupt_saved_file_falls_back_to_the_settings(tmp_path):
    path = tmp_path / "s.json"
    path.write_text("{not json")
    assert SourceSwitches(path).on == {API: True, MAX: False, FREE: True}
    path.write_text('{"api": "no", "max": true}')
    assert SourceSwitches(path).on == {API: True, MAX: True, FREE: True}


def test_save_failure_keeps_the_choice_until_restart(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    sw = SourceSwitches(blocker / "s.json")
    assert sw.set(MAX, True) and sw.is_on(MAX)


def test_never_turns_off_the_last_brain(tmp_path):
    sw = SourceSwitches(tmp_path / "s.json")
    skill = BrainSourcesSkill(sw)
    assert skill.switch(API, False) == SAID_LAST_API  # no free brain set up yet
    assert sw.is_on(API)
    sw.free_ready = True
    assert "stopped using the API" in skill.switch(API, False)
    assert skill.switch(FREE, False) == SAID_LAST_FREE
    assert sw.is_on(FREE)


def test_already_and_status(tmp_path):
    sw = SourceSwitches(tmp_path / "s.json")
    skill = BrainSourcesSkill(sw)
    assert skill.switch(API, True) == "The API is already on."
    assert status_line(sw) == "I'm using the API and free models. The Max plan is off."
    assert asyncio.run(skill.run(SkillContext(), "status")) == status_line(sw)
    assert asyncio.run(skill.run(SkillContext(), (MAX, True))).startswith("Okay")


def test_tool_switches_and_rejects_unknown_sources(tmp_path):
    skill = BrainSourcesSkill(SourceSwitches(tmp_path / "s.json"))
    tool = SetBrainSourceTool(skill)
    ctx = SimpleNamespace(cancelled=asyncio.Event())
    result = asyncio.run(tool.run({"source": "max", "on": True}, ctx))
    assert not result.ok and result.text == SAID_TOOL_ON and not skill.sw.is_on(MAX)  # never on by the model
    skill.sw.set(MAX, True)
    assert asyncio.run(tool.run({"source": "max", "on": False}, ctx)).ok and not skill.sw.is_on(MAX)
    assert not asyncio.run(tool.run({"source": "other", "on": False}, ctx)).ok


def test_unknown_keys_in_the_saved_file_are_ignored(tmp_path):
    path = tmp_path / "s.json"
    path.write_text('{"max": true, "other": false, "api": false}')
    sw = SourceSwitches(path)
    assert sw.on == {API: False, MAX: True, FREE: True} and set(sw.on) == {API, MAX, FREE}


def test_found_and_uses_the_shared_switches():
    assert BrainSourcesSkill in discover()
    skill = BrainSourcesSkill()
    assert skill.setup(SkillContext())
    assert skill.sw is sources.switches()
    assert skill.sw.path != sources.PROJECT_ROOT / "data" / "brain_sources.json"  # tests use a temp file


# ---------------------------------------------------------------- local first by voice (#47)


@pytest.mark.parametrize("text,expected", [
    ("ARVEX, use local first", (LOCAL_FIRST, True)),
    ("turn on local first please", (LOCAL_FIRST, True)),
    ("turn local first on", (LOCAL_FIRST, True)),
    ("switch on local first", (LOCAL_FIRST, True)),
    ("start using local first", (LOCAL_FIRST, True)),
    ("use the local brain first", (LOCAL_FIRST, True)),
    ("local first on", (LOCAL_FIRST, True)),
    ("stop using local first", (LOCAL_FIRST, False)),
    ("Turn off local first.", (LOCAL_FIRST, False)),
    ("turn local first off", (LOCAL_FIRST, False)),
    ("switch off local first", (LOCAL_FIRST, False)),
    ("don't use local first", (LOCAL_FIRST, False)),
    ("local first off", (LOCAL_FIRST, False)),
    ("ARVEX, which brain are you using?", "status"),
    ("what brain are you using", "status"),
    ("which brain is on?", "status"),
    ("is local first on?", "status"),
    ("are you using local first", "status"),
])
def test_local_first_phrases(text, expected):
    assert sources_command(text) == expected


@pytest.mark.parametrize("text", ["use the local brain to write a poem", "use local first for this one",
                                  "what is local first?", "should I use local first?", "turn off the local brain",
                                  "is the local brain on", "unload the local brain",
                                  "which brain is better, Claude or Qwen?"])
def test_local_first_near_misses(text):
    assert sources_command(text) is None


def _run(skill, brain, request):
    return asyncio.run(skill.run(SkillContext(assistant=SimpleNamespace(brain=brain)), request))


def _brain(client=True, backup=True, local_first=False):
    local = FakeProvider() if backup is True else backup
    return Brain(FakeClient() if client else None, model="m", backup=local or None, local_first=local_first)


def test_use_local_first_turns_it_on_saves_it_and_never_asks_claude(tmp_path):
    skill = BrainSourcesSkill(SourceSwitches(tmp_path / "s.json"))
    brain = _brain()
    assert _run(skill, brain, (LOCAL_FIRST, True)) == SAID_LF_ON
    assert brain.local_first and router.enabled()
    assert (tmp_path / ".env").read_text(encoding="utf-8") == "ARVEX_LOCAL_FIRST=true\n"  # kept after a restart
    assert brain.client.requests == []
    assert _run(skill, brain, (LOCAL_FIRST, True)) == "Local first is already on."
    assert _run(skill, brain, (LOCAL_FIRST, False)) == SAID_LF_OFF
    assert not brain.local_first and not router.enabled()
    assert (tmp_path / ".env").read_text(encoding="utf-8") == "ARVEX_LOCAL_FIRST=false\n"
    assert _run(skill, brain, (LOCAL_FIRST, False)) == "Local first is already off."


@pytest.mark.parametrize("cloud", [False, True])
def test_no_local_brain_says_so_and_saves_nothing(tmp_path, cloud):
    skill = BrainSourcesSkill(SourceSwitches(tmp_path / "s.json"))
    brain = _brain(backup=FakeProvider(kind=FREE_CLOUD) if cloud else None)
    assert _run(skill, brain, (LOCAL_FIRST, True)) == SAID_LF_NO_LOCAL
    assert not brain.local_first and not router.enabled() and not (tmp_path / ".env").exists()
    assert _run(skill, None, (LOCAL_FIRST, True)) == SAID_LF_NO_LOCAL  # no assistant at all


def test_stop_clears_a_saved_setting_that_had_no_local_brain(tmp_path, monkeypatch):
    monkeypatch.setenv(router.ENV, "true")  # in .env, but Brain turned it off at start: no local backup
    skill = BrainSourcesSkill(SourceSwitches(tmp_path / "s.json"))
    assert _run(skill, _brain(backup=None), (LOCAL_FIRST, False)) == SAID_LF_OFF
    assert not router.enabled() and "ARVEX_LOCAL_FIRST=false" in (tmp_path / ".env").read_text(encoding="utf-8")


def test_free_models_off_saves_it_but_says_claude_still_answers(tmp_path):
    sw = SourceSwitches(tmp_path / "s.json")
    sw.set(FREE, False)
    skill = BrainSourcesSkill(sw)
    brain = _brain()
    assert _run(skill, brain, (LOCAL_FIRST, True)) == SAID_LF_FREE_OFF
    assert brain.local_first and router.enabled() and not sw.is_on(FREE)  # free models stay off
    assert _run(skill, brain, "status").endswith("Local first is on but paused, because free models are off.")


def test_no_key_answers_locally_already(tmp_path):
    skill = BrainSourcesSkill(SourceSwitches(tmp_path / "s.json"))
    brain = _brain(client=False)
    assert _run(skill, brain, (LOCAL_FIRST, True)) == SAID_LF_NO_KEY
    assert not (tmp_path / ".env").exists()
    assert _run(skill, brain, "status") == SAID_NO_KEY_STATUS
    brain.set_local_first(True)
    assert _run(skill, brain, (LOCAL_FIRST, False)) == SAID_LF_OFF_NO_KEY
    assert not router.enabled()


def test_a_failed_save_still_applies_now_and_says_it_wont_last(tmp_path, monkeypatch):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    monkeypatch.setattr(router, "PROJECT_ROOT", blocker)  # .env inside a file: can't be written
    skill = BrainSourcesSkill(SourceSwitches(tmp_path / "s.json"))
    brain = _brain()
    assert _run(skill, brain, (LOCAL_FIRST, True)) == SAID_LF_ON + SAID_LF_NOT_SAVED
    assert brain.local_first


@pytest.mark.parametrize("local_first, free_on, backup, client, ending", [
    (False, True, True, True, "The Max plan is off. Local first is off."),
    (True, True, True, True, "Local first is on, so easy questions stay on this PC."),
    (True, False, True, True, "Local first is on but paused, because free models are off."),
    (True, True, None, True, "Local first is off."),  # no local backup: Brain keeps it off
    (False, False, None, True, "Local first is off."),
    (False, True, True, False, SAID_NO_KEY_STATUS),
    (True, True, True, False, SAID_NO_KEY_STATUS),
])
def test_status_says_whether_local_first_really_applies(tmp_path, local_first, free_on, backup, client, ending):
    sw = SourceSwitches(tmp_path / "s.json")
    sw.set(FREE, free_on)
    line = status_line(sw, _brain(client=client, backup=backup, local_first=local_first))
    assert line.endswith(ending) and line.count("Local first") <= 1
    assert status_line(sw) == status_line(sw, None)  # no brain known: the sources only, as before

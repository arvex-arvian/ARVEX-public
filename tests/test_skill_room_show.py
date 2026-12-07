"""The room show skill (#1719): the two voice switches, their saved file, and the start-up/sleep hooks."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from arvex.assistant import Assistant
from arvex.skills import SkillContext
from arvex.skills.room_show import DESK_OFF, DESK_ON, SAVE_FAILED, SHOW_OFF, SHOW_ON, RoomShowSkill, read_saved
from arvex.tools import Tier

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .show_link_helpers import wait_for
from .test_room_show import FakeDesk, FakeLights, make


def build(tmp_path, monkeypatch=None, env=None):
    for key, value in (env or {}).items():
        monkeypatch.setenv(key, value)
    skill = RoomShowSkill(settings_file=tmp_path / "room_show.json")
    assert skill.setup(SkillContext()) is True
    return skill


@pytest.mark.parametrize("text, want", [
    ("turn the wake show on", ("scenes", True)), ("ARVEX, turn the wake show off", ("scenes", False)),
    ("turn on the wake show", ("scenes", True)), ("switch off the room show", ("scenes", False)),
    ("turn desk moves on", ("desk", True)), ("please turn the desk moves off", ("desk", False)),
    ("turn the desk movement on", ("desk", True)),
    ("what is the wake show", None), ("turn the wake show on in an hour", None), ("wake scene", None),
    ("turn the desk on", None), ("", None),
])
def test_match(tmp_path, text, want):
    assert build(tmp_path).match(text) == want


async def test_off_by_default_then_voice_turns_it_on_and_it_is_kept(tmp_path):
    skill = build(tmp_path)
    assert (skill.settings.scenes, skill.settings.desk) == (False, False)
    assert await skill.run(SkillContext(), ("scenes", True)) == SHOW_ON
    assert skill.settings.scenes is True and skill.show.wake("start") is not None  # the shared settings object
    await skill.show.stop()
    assert await skill.run(SkillContext(), ("desk", True)) == DESK_ON
    assert json.loads((tmp_path / "room_show.json").read_text(encoding="utf-8")) == \
        {"v": 1, "scenes": True, "desk": True}
    assert await skill.run(SkillContext(), ("desk", False)) == DESK_OFF
    again = build(tmp_path)  # a restart
    assert (again.settings.scenes, again.settings.desk) == (True, False)


async def test_turning_the_show_off_ends_one_that_is_playing(tmp_path):
    skill = build(tmp_path)
    skill.settings.scenes = skill.settings.desk = True
    skill.show, _, _, desk, _ = make(desk=FakeDesk(hang=True))
    skill.show.settings = skill.settings
    task = skill.show.wake("wake")
    await wait_for(lambda: desk.moving)  # #2206: the move is under way, not a fixed sleep
    await skill.run(SkillContext(), ("scenes", False))
    assert desk.halts == 1 and task.done() and skill.settings.scenes is False
    assert skill.show.wake("wake") is None


async def test_saying_the_same_switch_again_changes_nothing(tmp_path):
    skill = build(tmp_path)
    assert await skill.run(SkillContext(), ("scenes", False)) == SHOW_OFF
    assert not (tmp_path / "room_show.json").exists()


async def test_a_failed_save_changes_nothing_and_says_so(tmp_path):
    skill = RoomShowSkill(settings_file=tmp_path / "blocked" / "room_show.json")
    skill.setup(SkillContext())
    (tmp_path / "blocked").write_text("a file, not a folder", encoding="utf-8")
    assert await skill.run(SkillContext(), ("scenes", True)) == SAVE_FAILED
    assert skill.settings.scenes is False


def test_env_sets_the_default_and_the_saved_file_wins(tmp_path, monkeypatch):
    assert build(tmp_path, monkeypatch, {"ARVEX_SCENES": "true"}).settings.scenes is True
    (tmp_path / "room_show.json").write_text('{"v": 1, "scenes": false}', encoding="utf-8")
    assert build(tmp_path).settings.scenes is False


def test_a_broken_saved_file_means_nothing_saved(tmp_path):
    path = tmp_path / "room_show.json"
    for text in ("", "{not json", "[1]", '{"scenes": "yes", "desk": 1, "other": true}'):
        path.write_text(text, encoding="utf-8")
        assert read_saved(path) == {}
    assert read_saved(tmp_path / "missing.json") == {}


def test_turning_on_needs_the_owner_turning_off_does_not(tmp_path):
    skill = build(tmp_path)
    assert skill.tier_for(("scenes", True)) is Tier.CONFIRM and skill.tier_for(("desk", True)) is Tier.CONFIRM
    assert skill.tier_for(("scenes", False)) is Tier.SAFE and skill.tier_for(("desk", False)) is Tier.SAFE


async def test_the_default_show_plays_the_wake_scene_through_the_lights_skill(tmp_path):
    played = []

    class Lights:
        name = "lights"

        async def run(self, ctx, request):
            played.append(request)
            return "ok"

    ctx = SkillContext(assistant=SimpleNamespace(skills=[Lights()]))
    skill = RoomShowSkill(settings_file=tmp_path / "room_show.json")
    skill.setup(ctx)
    skill.settings.scenes = True
    await skill.show.wake("start")
    await skill.show.sleep()
    assert played == [("scene", "wake"), ("scene", "sleep")]
    await skill.close()


async def test_missing_lights_skill_is_logged_and_nothing_breaks(tmp_path):
    skill = RoomShowSkill(settings_file=tmp_path / "room_show.json")
    skill.setup(SkillContext(assistant=SimpleNamespace(skills=[])))
    skill.settings.scenes = True
    await skill.show.wake("start")  # no exception


@pytest.fixture
async def running():
    tasks = []

    def start(assistant):
        tasks.append(asyncio.create_task(assistant.run()))
        return assistant

    yield start
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


async def test_startup_sleep_and_wake_run_the_show_when_on(running, tmp_path):
    skill = build(tmp_path)
    skill.settings.scenes = True
    lights = FakeLights()
    skill.show.lights = lights
    hub, brain = RecordingHub(), FakeBrain()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, skills=[skill]))
    await wait_for(lambda: lights.scenes == ["wake"])  # the real start-up
    assistant.ask("go to sleep")
    await wait_for(lambda: lights.scenes == ["wake", "sleep"])
    assistant.ask("what time is it")
    await wait_for(lambda: lights.scenes == ["wake", "sleep", "wake"] and brain.prompts == ["what time is it"])


async def test_nothing_plays_when_the_show_is_off(running, tmp_path):
    skill = build(tmp_path)
    lights = FakeLights()
    skill.show.lights = lights
    hub, brain = RecordingHub(), FakeBrain()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, skills=[skill]))
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assistant.ask("what time is it")
    await wait_for(lambda: brain.prompts == ["what time is it"])
    assert lights.scenes == []

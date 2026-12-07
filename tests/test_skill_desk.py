"""The standing desk by voice (#1664): phrases, the URL allow-list, the empty config, the gate and the action log.
The bridge is a fake: no serial port, no network."""

import asyncio
import json
import time
from types import SimpleNamespace

import pytest

from arvex.actionlog import ActionLog
from arvex.skills import SkillContext, discover, find_skill, load_skills
from arvex.skills._desk_last import read_last, save_last
from arvex.skills._desk_words import desk_stop_words
from arvex.skills.desk import (
    AT_THE_PC,
    NOT_SET,
    NOT_YOUR_VOICE,
    PAUSED,
    STOPPED,
    SWITCHED_OFF,
    UNREACHABLE,
    WHICH,
    DeskSkill,
)
from arvex.tools.policy import ToolPolicy, deny_all

from .test_show_desk import Bridge, Clock


class FakeBridge:
    def __init__(self, ok=True, hang=False):
        self.ok, self.presses, self.stops = ok, [], 0
        self.answer = asyncio.Event()  # a hanging bridge answers /stop only once this is set
        if not hang:
            self.answer.set()

    async def press(self, button, ms):
        self.presses.append((button, ms))
        return self.ok

    async def stop(self):
        self.stops += 1
        await self.answer.wait()
        return self.ok


def skill_ctx(policy=None, paused=False):
    brain = SimpleNamespace(policy=policy or ToolPolicy(), confirm=deny_all, pause=SimpleNamespace(paused=paused))
    return SkillContext(assistant=SimpleNamespace(brain=brain))


def desk(bridge=None, ctx=None, clock=None):
    clock = clock or Clock()  # a preset's two presses are 1 s apart: no real waiting
    skill = DeskSkill(bridge if bridge is not None else FakeBridge(), clock=clock, sleep=clock.sleep)
    skill.setup(ctx or skill_ctx())
    return skill


async def say(skill, text, ctx=None):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(ctx or skill._ctx, request)


UP, DOWN = [("up", 1000)], [("down", 1000)]  # a nudge is one press
M1, M2, M3, M4 = ([(f"m{n}", 500)] * 2 for n in range(1, 5))  # a preset is a wake press, then the preset (#1945)


@pytest.mark.parametrize("text, presses, reply", [
    ("desk up", UP, "Desk up."),
    ("ARVEX, raise the desk", UP, "Desk up."),
    ("desk down", DOWN, "Desk down."),
    ("lower my desk please", DOWN, "Desk down."),
    ("standing desk", M4, "Standing."),
    ("desk to standing", M4, "Standing."),
    ("sitting desk", M1, "Sitting."),
    ("desk to sitting", M1, "Sitting."),
    ("desk preset 1", M1, "Sitting."),  # M1 is sitting and M4 standing
    ("desk preset two", M2, "Preset 2."),
    ("desk preset three", M3, "Preset 3."),
    ("desk preset 4", M4, "Standing."),
    ("desk to standing position", M4, "Standing."),  # "position" with no number is just a word
    ("sitting position desk", M1, "Sitting."),
    ("desk position 2", M2, "Preset 2."),
    ("move the desk up", UP, "Desk up."),
    ("ARVEX, can you raise the desk", UP, "Desk up."),
])
async def test_each_phrase_presses_its_button_and_answers_once_after_it_was_sent(text, presses, reply):
    bridge = FakeBridge()
    assert await say(desk(bridge), text) == reply
    assert bridge.presses == presses


@pytest.mark.parametrize("text, button", [("desk preset 3", "m3"), ("standing desk", "m4"), ("sitting desk", "m1")])
async def test_a_preset_wakes_the_keypad_then_presses_it_again_1_s_later(text, button):
    clock = Clock()
    bridge = Bridge(clock)
    started = clock()
    await say(desk(bridge, clock=clock), text)
    assert bridge.presses == [(button, 500, started), (button, 500, started + 1.0)] and bridge.stops == 0


async def test_the_stop_button_in_a_presets_gap_sends_only_stop():
    gap = asyncio.Event()

    async def sleep(seconds):
        await gap.wait()  # the skill waits between the wake press and the preset press

    bridge = FakeBridge()
    skill = desk(bridge)
    skill._sleep = sleep
    save_last("m1")
    turn = asyncio.create_task(say(skill, "standing desk"))
    await asyncio.sleep(0.01)
    assert bridge.presses == [("m4", 500)]
    assert await skill.stop_now(None) == STOPPED  # the face's Stop button
    gap.set()
    assert await turn == STOPPED  # said once, never "Standing." or "I can't reach the desk."
    assert bridge.presses == [("m4", 500)] and bridge.stops == 1
    assert read_last() == "unknown"


async def test_tools_paused_in_a_presets_gap_send_no_preset_press():
    ctx = skill_ctx()
    skill = desk(ctx=ctx)

    async def sleep(seconds):
        ctx.assistant.brain.pause.paused = True  # paused by something that never calls the desk's stop_now

    skill._sleep = sleep
    assert await say(skill, "standing desk") == PAUSED
    assert skill.bridge.presses == [("m4", 500)] and skill.bridge.stops == 0


async def test_a_failed_wake_press_sends_no_preset_press():
    bridge = FakeBridge(ok=False)
    assert await say(desk(bridge), "desk preset 2") == UNREACHABLE
    assert bridge.presses == [("m2", 500)] and bridge.stops == 0


@pytest.mark.parametrize("text", ["desk", "desk preset", "desk preset nine", "desk up down", "standing desk up",
                                  "desk to position"])
async def test_an_unclear_phrase_asks_and_moves_nothing(text):
    bridge = FakeBridge()
    assert await say(desk(bridge), text) == WHICH
    assert bridge.presses == [] and bridge.stops == 0


@pytest.mark.parametrize("text", ["don't lower the desk", "never raise my desk", "the desk doesn't go up",
                                  "do not lower the desk", "no standing desk", "desk won't go down",
                                  "find me a standing desk", "buy a standing desk", "turn off the desk lamp",
                                  "clean my desk", "desk something", "you can't lower the desk"])
def test_a_negated_or_unrelated_sentence_never_moves_the_desk(text):
    assert desk().match(text) is None  # not the desk's: the phrase goes on to Claude


@pytest.mark.parametrize("text", ["stop raising the desk", "halt the desk going up", "stop the desk going down",
                                  "desk stop", "stop the desk now"])
async def test_a_stop_that_names_a_movement_still_stops(text):
    bridge = FakeBridge()
    skill = desk(bridge)
    assert desk_stop_words(text) == "desk"
    assert await skill.stop_now(text) == STOPPED
    assert await say(skill, text) == STOPPED  # and if the words only reach run(), they stop too, never ask
    assert bridge.stops == 2 and bridge.presses == []


async def test_a_stop_cut_off_by_the_assistant_is_never_sent_again():
    bridge = FakeBridge(hang=True)
    skill = desk(bridge)
    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(skill.stop_now("desk stop"), 0.05)  # what `_one_stop` does on a hung bridge
    assert await say(skill, "desk stop") == UNREACHABLE  # the same words reaching run(): no retry
    assert bridge.stops == 1
    bridge.answer.set()
    assert await say(skill, "desk stop") == STOPPED  # a new stop after that is sent as usual
    assert bridge.stops == 2


def voice(verdict, trigger="wake"):
    return SimpleNamespace(trigger=trigger, verdict=verdict, score=None, reason="")


@pytest.mark.parametrize("speaker, moved", [
    (voice("unknown"), False), (None, False), (voice("match"), True), (voice("unknown", "hotkey"), True)])
async def test_with_the_voice_lock_on_a_preset_needs_a_known_voice(speaker, moved):
    bridge = FakeBridge()
    ctx = skill_ctx(ToolPolicy(voice_lock="actions"))
    ctx.speaker = speaker
    skill = desk(bridge, ctx)
    assert await say(skill, "standing desk", ctx) == ("Standing." if moved else NOT_YOUR_VOICE)
    assert bridge.presses == (M4 if moved else [])
    assert await say(skill, "desk up", ctx) == "Desk up."  # a 1 s nudge stays SAFE for any voice


@pytest.mark.parametrize("text", ["what's a good desk height", "how high should my desk be",
                                  "is the desk up", "move the lamp up", "stop", "turn the volume up",
                                  "I bought a new desk lamp for the living room yesterday"])
def test_questions_and_other_sentences_are_not_for_the_desk(text):
    found = find_skill(load_skills(SkillContext()), text)
    assert found is None or found[0].name != "desk"


def test_the_skill_is_found_and_offers_claude_no_tool():
    assert DeskSkill in discover()
    assert desk().tools() == []


def test_an_empty_url_leaves_the_skill_on_but_with_no_bridge(monkeypatch):
    monkeypatch.setenv("ARVEX_DESK_URL", "")
    skill = DeskSkill()
    assert skill.setup(SkillContext()) is True and skill.bridge is None


async def test_with_no_bridge_desk_phrases_say_it_isnt_set_up(monkeypatch):
    monkeypatch.setenv("ARVEX_DESK_URL", "")
    skill = DeskSkill()
    skill.setup(skill_ctx())
    assert await say(skill, "desk up") == NOT_SET
    assert await say(skill, "desk") == NOT_SET
    assert await skill.stop_now("desk stop") is None


@pytest.mark.parametrize("url", ["http://8.8.8.8:8790", "http://localhost:8790", "https://127.0.0.1:8790"])
def test_a_refused_url_turns_the_desk_off_with_one_log_line(monkeypatch, caplog, url):
    monkeypatch.setenv("ARVEX_DESK_URL", url)
    skill = DeskSkill()
    with caplog.at_level("WARNING", logger="arvex.skills.desk"):
        assert skill.setup(SkillContext()) is True
    assert skill.bridge is None
    assert len(caplog.records) == 1 and url not in caplog.text


def test_an_allowed_url_sets_up_the_bridge(monkeypatch):
    monkeypatch.setenv("ARVEX_DESK_URL", "http://127.0.0.1:8790/")
    skill = DeskSkill()
    skill.setup(SkillContext())
    assert skill.bridge.base == "http://127.0.0.1:8790"


async def test_the_bridge_being_down_says_so_once(tmp_path):
    bridge = FakeBridge(ok=False)
    path = tmp_path / "actions.jsonl"
    skill = desk(bridge, skill_ctx(ToolPolicy(actions=ActionLog(path))))
    assert await say(skill, "desk up") == UNREACHABLE
    assert bridge.presses == [("up", 1000)]  # one call, no retry
    line = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    assert (line["tool"], line["ok"]) == ("desk_press", False)


async def test_every_press_and_stop_reaches_the_action_log(tmp_path):
    path = tmp_path / "actions.jsonl"
    skill = desk(FakeBridge(), skill_ctx(ToolPolicy(actions=ActionLog(path))))
    await say(skill, "desk to standing")
    assert await say(skill, "desk stop") == STOPPED
    lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
    assert [(x["tool"], x["decision"], x["ok"], x["tier"]) for x in lines] == [
        ("desk_press", "allowed", True, "safe"), ("desk_press", "allowed", True, "safe")]
    assert "m4" in json.dumps(lines[0]) and "stop" in json.dumps(lines[1])


async def test_paused_tools_leave_the_desk_alone():
    bridge = FakeBridge()
    assert await say(desk(bridge, skill_ctx(paused=True)), "desk up") == PAUSED
    assert bridge.presses == []


async def test_desk_press_switched_off_by_the_enabled_list_moves_nothing():
    bridge = FakeBridge()
    skill = desk(bridge, skill_ctx(ToolPolicy(enabled=frozenset({"get_weather"}))))
    assert await say(skill, "desk up") == SWITCHED_OFF
    assert bridge.presses == []


async def test_a_paused_desk_still_stops():
    bridge = FakeBridge()
    assert await say(desk(bridge, skill_ctx(paused=True)), "stop the desk") == STOPPED
    assert bridge.stops == 1


async def test_a_phone_ask_never_moves_the_desk_but_can_stop_it():
    bridge = FakeBridge()
    ctx = skill_ctx()
    ctx.speaker = SimpleNamespace(trigger="remote", verdict="unknown", score=None, reason="voice_lock_off")
    skill = desk(bridge, ctx)
    assert await say(skill, "desk up", ctx) == AT_THE_PC
    assert await say(skill, "desk stop", ctx) == STOPPED
    assert bridge.presses == [] and bridge.stops == 1


async def test_a_press_starts_the_stop_window():
    skill = desk()
    before = time.monotonic()
    await say(skill, "desk up")
    assert skill._last_press is not None and skill._last_press >= before

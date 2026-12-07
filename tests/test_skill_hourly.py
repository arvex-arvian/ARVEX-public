"""Announce the hour out loud, turned on and off by voice (#794)."""

import asyncio
import sys
from datetime import datetime
from types import SimpleNamespace

import pytest

from arvex.assistant import Assistant
from arvex.hub import LISTENING, SLEEPING, SPEAKING, THINKING
from arvex.selfstate import SelfState
from arvex.skills import SkillContext, discover
from arvex.skills.hourly import (
    SAID_OFF,
    SAID_ON,
    SAID_STATUS_OFF,
    SAID_STATUS_ON,
    HourlySetting,
    HourlySkill,
    hour_line,
    hourly_command,
)

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)


@pytest.mark.parametrize("text", ["announce the hour", "ARVEX, announce the hour.", "tell me the time every hour",
                                  "hourly chime on", "Please announce the hours", "turn on the hourly chime"])
def test_on_phrases(text):
    assert hourly_command(text) == "on"


@pytest.mark.parametrize("text", ["stop announcing the hour", "hourly chime off", "Stop announcing the hour, please.",
                                  "turn off the hourly chime", "turn the hourly chime off"])
def test_off_phrases(text):
    assert hourly_command(text) == "off"


@pytest.mark.parametrize("text", ["are you announcing the hour?", "Are you still announcing the hour"])
def test_status_phrases(text):
    assert hourly_command(text) == "status"


@pytest.mark.parametrize("text", ["what's the time?", "how many hours until five?", "remind me in an hour",
                                  "announce the meeting", "don't announce the hour", "do not announce the hour",
                                  "never announce the hour", "announce the hour when the build finishes", ""])
def test_not_hourly_commands(text):
    assert hourly_command(text) is None


@pytest.mark.parametrize(("hour", "line"), [(0, "It's midnight."), (12, "It's noon."),
                                            (15, "It's three o'clock, sir."), (1, "It's one o'clock, sir."),
                                            (23, "It's eleven o'clock, sir."), (11, "It's eleven o'clock, sir.")])
def test_hour_wording(hour, line):
    assert hour_line(datetime(2026, 10, 27, hour, 0, 5)) == line


def test_off_by_default_and_the_choice_reloads(tmp_path):
    path = tmp_path / "hourly.json"
    setting = HourlySetting(path)
    assert setting.on is False
    setting.on = True
    setting.save()
    assert HourlySetting(path).on is True


@pytest.mark.parametrize("content", ["{not json", '{"on": "yes"}', "[true]", ""])
def test_a_broken_saved_file_means_off(tmp_path, content, caplog):
    path = tmp_path / "hourly.json"
    path.write_text(content, encoding="utf-8")
    assert HourlySetting(path).on is False
    assert "can't be read" in caplog.text


def test_found_with_the_other_skills_and_saved_next_to_the_database(tmp_path):
    assert HourlySkill in discover()
    skill = HourlySkill()
    assert skill.setup(SkillContext(settings=SimpleNamespace(db_path=tmp_path / "arvex.db")))
    assert skill.setting.saved_path == tmp_path / "hourly.json"
    assert skill.setting.on is False


# -- the timer, with a fake clock and fake gates

class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


class FakeAssistant:
    def __init__(self, spoken: bool = True) -> None:
        self.said: list[str] = []
        self.spoken = spoken
        self.self_state = SelfState()

    async def say(self, text: str) -> bool:
        self.said.append(text)
        return self.spoken

    def seconds_since_heard(self) -> float | None:
        return None


def make(tmp_path, at=datetime(2026, 10, 27, 15, 0, 5), present=True, quiet="", on=True):
    clock = Clock(at)
    hub, assistant = RecordingHub(), FakeAssistant()
    setting = HourlySetting(tmp_path / "hourly.json")
    setting.on = on
    gates = SimpleNamespace(present=present)
    skill = HourlySkill(setting, now=clock, present=lambda: gates.present)
    ctx = SkillContext(settings=SimpleNamespace(quiet_hours=quiet, presence_minutes=5.0), hub=hub,
                       assistant=assistant)
    skill.setup(ctx)
    return skill, clock, hub, assistant, gates


async def test_speaks_once_at_the_full_hour(tmp_path):
    skill, clock, hub, assistant, _ = make(tmp_path)
    assert await skill.tick() == "It's three o'clock, sir."
    clock.now = datetime(2026, 10, 27, 15, 0, 40)  # the timer wakes again in the same minute
    assert await skill.tick() is None
    assert assistant.said == ["It's three o'clock, sir."]
    clock.now = datetime(2026, 10, 27, 16, 0, 1)
    assert await skill.tick() == "It's four o'clock, sir."
    await skill.close()


async def test_noon_and_midnight(tmp_path):
    skill, clock, hub, assistant, _ = make(tmp_path, at=datetime(2026, 10, 27, 12, 0, 1))
    await skill.tick()
    clock.now = datetime(2026, 10, 28, 0, 0, 1)
    await skill.tick()
    assert assistant.said == ["It's noon.", "It's midnight."]
    await skill.close()


async def test_nothing_outside_the_first_minute_or_when_off(tmp_path):
    skill, clock, hub, assistant, _ = make(tmp_path, at=datetime(2026, 10, 27, 15, 1, 0))
    assert await skill.tick() is None
    skill.setting.on = False
    clock.now = datetime(2026, 10, 27, 16, 0, 1)
    assert await skill.tick() is None
    assert assistant.said == []
    await skill.close()


@pytest.mark.parametrize("state", [SLEEPING, LISTENING, THINKING, SPEAKING])
async def test_skipped_while_asleep_or_busy_and_never_replayed(tmp_path, state):
    skill, clock, hub, assistant, _ = make(tmp_path)
    hub.state = state
    assert await skill.tick() is None
    hub.state = "idle"
    clock.now = datetime(2026, 10, 27, 15, 0, 40)  # free again in the same hour: still skipped, not held
    assert await skill.tick() is None
    assert assistant.said == []
    await skill.close()


async def test_skipped_while_taking_notes(tmp_path):
    skill, clock, hub, assistant, _ = make(tmp_path)
    await hub.set_notes(True)
    hub.state = "idle"  # notes count even if the face shows another state
    assert await skill.tick() is None
    assert assistant.said == []
    await skill.close()


async def test_skipped_when_away(tmp_path):
    skill, clock, hub, assistant, gates = make(tmp_path, present=False)
    assert await skill.tick() is None
    gates.present = True
    clock.now = datetime(2026, 10, 27, 15, 0, 50)
    assert await skill.tick() is None  # back in the same hour: not replayed
    clock.now = datetime(2026, 10, 27, 16, 0, 0)
    assert await skill.tick() == "It's four o'clock, sir."
    await skill.close()


async def test_skipped_in_quiet_hours(tmp_path):
    skill, clock, hub, assistant, _ = make(tmp_path, at=datetime(2026, 10, 27, 23, 0, 2), quiet="22:00-07:00")
    assert await skill.tick() is None
    clock.now = datetime(2026, 10, 28, 7, 0, 2)
    assert await skill.tick() == "It's seven o'clock, sir."
    assert assistant.said == ["It's seven o'clock, sir."]
    await skill.close()


@pytest.mark.skipif(sys.platform == "win32", reason="reads the real keyboard idle time on Windows")
async def test_away_by_the_notifier_rule_when_never_heard(tmp_path):
    """No fake presence: the notifier's Presence rule, off Windows and with nothing heard yet, is away."""
    hub, assistant = RecordingHub(), FakeAssistant()
    setting = HourlySetting(None)
    setting.on = True
    skill = HourlySkill(setting, now=Clock(datetime(2026, 10, 27, 15, 0, 5)))
    skill.setup(SkillContext(settings=SimpleNamespace(quiet_hours="", presence_minutes=5.0), hub=hub,
                             assistant=assistant))
    assert await skill.tick() is None
    assert assistant.said == []
    await skill.close()


async def test_a_line_not_spoken_is_not_retried(tmp_path):
    skill, clock, hub, assistant, _ = make(tmp_path)
    assistant.spoken = False  # no face, or ARVEX stayed busy
    assert await skill.tick() is None
    clock.now = datetime(2026, 10, 27, 15, 0, 40)
    assert await skill.tick() is None
    assert assistant.said == ["It's three o'clock, sir."]
    await skill.close()


async def test_nothing_goes_to_the_notifier(tmp_path):
    skill, clock, hub, assistant, _ = make(tmp_path)
    sent = []
    skill._ctx.notifier = SimpleNamespace(notify=lambda *a, **k: sent.append(a), send_to=lambda *a: sent.append(a))
    await skill.tick()
    assert sent == []
    assert assistant.said == ["It's three o'clock, sir."]
    await skill.close()


async def test_the_timer_wakes_at_the_hour_and_stops_when_turned_off(tmp_path):
    clock = Clock(datetime(2026, 10, 27, 14, 59, 50))
    sleeps: list[float] = []
    woke = asyncio.Event()

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock.now = datetime(2026, 10, 27, 15, 0, 0, 500000)
        woke.set()
        await asyncio.sleep(0)

    hub, assistant = RecordingHub(), FakeAssistant()
    setting = HourlySetting(tmp_path / "hourly.json")
    setting.on = True
    skill = HourlySkill(setting, now=clock, sleep=sleep, present=lambda: True)
    ctx = SkillContext(settings=SimpleNamespace(quiet_hours="", presence_minutes=5.0), hub=hub, assistant=assistant)
    skill.setup(ctx)  # saved on: the timer starts with ARVEX
    await wait_for(lambda: assistant.said)
    assert sleeps[0] == pytest.approx(10.5)  # aims just past the hour, not the full 30 s check
    assert assistant.said == ["It's three o'clock, sir."]
    assert await skill.run(ctx, "off") == SAID_OFF
    await wait_for(lambda: skill._task is None)
    await skill.close()
    assert HourlySetting(tmp_path / "hourly.json").on is False


@pytest.mark.parametrize("on", [True, False])
async def test_the_saved_choice_reaches_self_state_on_start(tmp_path, on):
    skill, _, _, assistant, _ = make(tmp_path, on=on)
    assert assistant.self_state.features["announcing the hour"] is on  # without a voice toggle
    await skill.close()


async def test_turned_on_mid_minute_waits_for_the_next_hour(tmp_path):
    skill, clock, hub, assistant, _ = make(tmp_path, on=False)
    assert await skill.run(skill._ctx, "on") == SAID_ON
    assert await skill.tick() is None  # turned on at 15:00:05: the next line is at 16:00
    clock.now = datetime(2026, 10, 27, 16, 0, 3)
    assert await skill.tick() == "It's four o'clock, sir."
    await skill.close()


async def test_on_off_and_ask(tmp_path):
    skill, clock, hub, assistant, _ = make(tmp_path, at=datetime(2026, 10, 27, 15, 20), on=False)
    ctx = skill._ctx
    assert await skill.run(ctx, "status") == SAID_STATUS_OFF
    assert await skill.run(ctx, "on") == SAID_ON
    assert await skill.run(ctx, "status") == SAID_STATUS_ON
    assert HourlySetting(tmp_path / "hourly.json").on is True
    assert assistant.self_state.features["announcing the hour"] is True
    assert await skill.run(ctx, "off") == SAID_OFF
    assert await skill.run(ctx, "status") == SAID_STATUS_OFF
    assert HourlySetting(tmp_path / "hourly.json").on is False
    await skill.close()


# -- through the assistant: answered locally, before the built-in commands could take them

def final_replies(hub):
    return [m["text"] for m in hub.of_type("transcript") if m["role"] == "assistant" and m["final"]]


@pytest.mark.parametrize(("said", "reply"), [("Announce the hour", SAID_ON), ("hourly chime on", SAID_ON),
                                             ("stop announcing the hour", SAID_OFF),
                                             ("are you announcing the hour?", SAID_STATUS_OFF)])
async def test_answered_without_claude(running, tmp_path, said, reply):  # noqa: F811
    hub, brain = RecordingHub(), FakeBrain()
    skill = HourlySkill(HourlySetting(tmp_path / "hourly.json"), now=Clock(datetime(2026, 10, 27, 15, 20)),
                        sleep=lambda s: asyncio.sleep(3600), present=lambda: True)
    ctx = SkillContext(hub=hub)
    skill.setup(ctx)
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, skills=[skill], skill_context=ctx))
    await wait_for(lambda: hub.states() == ["idle"])
    assistant.ask(said)
    await wait_for(lambda: hub.states()[-1] == "idle" and len(hub.states()) > 1)
    assert final_replies(hub)[-1] == reply
    assert brain.prompts == []
    await skill.close()


async def test_spoken_through_the_assistant_shows_the_speaking_state(running, tmp_path):  # noqa: F811
    hub, brain = RecordingHub(), FakeBrain()
    setting = HourlySetting(tmp_path / "hourly.json")
    skill = HourlySkill(setting, now=Clock(datetime(2026, 10, 27, 15, 0, 5)), present=lambda: True)
    ctx = SkillContext(settings=SimpleNamespace(quiet_hours="", presence_minutes=5.0), hub=hub)
    skill.setup(ctx)
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, skills=[skill], skill_context=ctx))
    await wait_for(lambda: hub.states() == ["idle"])
    setting.on = True
    assert await skill.tick() == "It's three o'clock, sir."
    assert hub.states()[-2:] == ["speaking", "idle"]
    assert [m["text"] for m in hub.of_type("speak")] == ["It's three o'clock, sir."]
    assert brain.prompts == []
    del assistant
    await skill.close()

"""Meetingport's voice commands and hotkey (#1473): fakes for the camera and the mic, no webcam, driver or Windows."""

import asyncio

import pytest

from arvex.assistant import Assistant, Event
from arvex.meetingport import webcam as webcam_mod
from arvex.meetingport.mic import MicGuard
from arvex.meetingport.vcam import VcamMissing
from arvex.meetingport.webcam import WebcamMissing
from arvex.skills import SkillContext, Turn, discover
from arvex.skills.meetingport import (
    SAID_ALREADY_COVERED,
    SAID_ALREADY_LIVE,
    SAID_ALREADY_OFF,
    SAID_ASK_COVERED,
    SAID_ASK_LIVE,
    SAID_ASK_LIVE_MUTED,
    SAID_BACK,
    SAID_BACK_MUTED,
    SAID_COVER,
    SAID_COVER_ENDPOINT,
    SAID_COVER_MIC_ON,
    SAID_MIC_STUCK,
    SAID_NO_DRIVER,
    SAID_NO_WEBCAM,
    SAID_OFF,
    SAID_ON,
    MeetingportSkill,
)

from .fakes import FakeBrain, FakeMic, FakeSynth, FakeTranscriber, RecordingHub
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)
from .test_meetingport import FakeMixer


class FakePump:
    def __init__(self):
        self.covered = False
        self.running = True
        self.closed = False
        self.source = self

    def set_covered(self, covered):
        self.covered = covered

    def latest(self):
        return None

    def close(self):
        self.closed = True
        self.running = False


class Opener:
    """Opens a FakePump, or raises what's queued in `errors` first (a missing driver or webcam)."""

    def __init__(self, *errors):
        self.errors = list(errors)
        self.pumps = []

    def __call__(self, index):
        if self.errors:
            raise self.errors.pop(0)
        pump = FakePump()
        self.pumps.append(pump)
        return pump


class FakeHub:
    def __init__(self):
        self.sent = []

    async def broadcast(self, message):
        self.sent.append(message)


def make(mixer=None, opener=None, mode="app"):
    mixer = mixer if mixer is not None else FakeMixer({"chrome.exe:10": False}, {"mic": False})
    skill = MeetingportSkill(MicGuard(mixer, mode=mode), opener or Opener())
    skill._ctx = SkillContext(hub=FakeHub())
    return skill, mixer


def turn(skill):
    return Turn("I'm back", "", (skill.name,), "voice", skill.name)


@pytest.fixture(autouse=True)
def _no_shared_webcam():
    yield
    webcam_mod.share(None)


# -- phrases


@pytest.mark.parametrize("text", ["ARVEX, cover me", "cover me", "Cover for me.", "Arvex, take my seat",
                                  "can you cover me please", "hey arvex cover for me now"])
def test_cover_phrases(text):
    assert MeetingportSkill().match(text) == "cover"


@pytest.mark.parametrize("text", ["Am I covered?", "arvex am I covered", "am I live"])
def test_ask_phrases(text):
    assert MeetingportSkill().match(text) == "ask"


@pytest.mark.parametrize("text", ["turn the meeting camera off", "meeting camera off", "switch off the meeting cam"])
def test_off_phrases(text):
    assert MeetingportSkill().match(text) == "off"


@pytest.mark.parametrize("text", ["turn the meeting camera on", "meeting camera on"])
def test_on_phrases(text):
    assert MeetingportSkill().match(text) == "on"


@pytest.mark.parametrize("text", ["I'm back", "ARVEX, I'm back", "i’m back", "I am back.", "Im back"])
def test_im_back_is_taken_only_while_covering(text):
    skill = MeetingportSkill()
    assert skill.match(text) is None  # live: it stays the wake-up phrase and small talk for Claude
    skill.state = "covered"
    assert skill.match(text) == "back"


@pytest.mark.parametrize("text", ["cover me with a blanket", "can you cover the meeting for me tomorrow",
                                  "who will cover for me at work", "take my seat belt off", "I'm back home",
                                  "I'm back at work tomorrow", "am I covered by insurance", "cover", "back",
                                  "turn the camera off", "is my meeting covered", ""])
def test_near_misses_are_left_for_other_commands_and_claude(text):
    skill = MeetingportSkill()
    skill.state = "covered"
    assert skill.match(text) is None


def test_the_skill_is_found_and_off_by_default(monkeypatch):
    assert MeetingportSkill in discover()
    monkeypatch.delenv("ARVEX_MEETINGPORT", raising=False)
    assert MeetingportSkill().setup(SkillContext()) is False


def test_the_setting_switches_it_on_with_its_options(monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_MEETINGPORT", "true")
    monkeypatch.setenv("ARVEX_MEETINGPORT_HOTKEY", "ctrl+alt+k")
    monkeypatch.setenv("ARVEX_MEETINGPORT_APPS", "Chrome.exe, firefox.exe")
    monkeypatch.setenv("ARVEX_MEETINGPORT_MIC", "loud")
    monkeypatch.setenv("ARVEX_WEBCAM_INDEX", "two")
    skill = MeetingportSkill()
    settings = type("S", (), {"db_path": str(tmp_path / "arvex.db")})()
    assert skill.setup(SkillContext(settings=settings)) is True  # no running loop: nothing opened yet
    assert skill.hotkey == "ctrl+alt+k" and skill.index == 0
    assert skill.mic.apps == ("chrome.exe", "firefox.exe")
    assert skill.mic.mode == "app"  # a wrong mode falls back to the default
    assert skill.mic.saved_path == tmp_path / "meetingport.json"
    assert skill.pump is None and skill.state == "off"


# -- cover, back and ask


async def test_cover_mutes_the_browser_then_shows_the_face_and_back_reverses_it():
    skill, mixer = make()
    await skill.start()
    pump = skill.pump
    assert skill.state == "live" and not pump.covered
    assert webcam_mod.shared_frame() is None and webcam_mod._shared is pump.source  # the camera tool shares it

    assert await skill.run(skill._ctx, "cover") == SAID_COVER
    assert pump.covered and mixer.sessions["chrome.exe:10"] is True
    assert mixer.devices == {"mic": False}  # ARVEX can still hear "I'm back"
    assert await skill.run(skill._ctx, "ask") == SAID_ASK_COVERED
    assert await skill.run(skill._ctx, "cover") == SAID_ALREADY_COVERED

    assert await skill.run(skill._ctx, "back") == SAID_BACK
    assert not pump.covered
    assert await skill.run(skill._ctx, "ask") == SAID_ASK_LIVE
    assert mixer.sessions["chrome.exe:10"] is True  # not yet: "welcome back" would go into the meeting
    skill.after_turn(turn(skill))  # the reply has been spoken
    await wait_for(lambda: mixer.sessions["chrome.exe:10"] is False)
    assert await skill.run(skill._ctx, "back") == SAID_ALREADY_LIVE
    await skill.close()


async def test_the_face_is_told_the_state_and_how_the_mic_is_muted_never_any_pixels():
    skill, _ = make()
    await skill.start()
    await skill.cover()
    await skill.back()
    assert skill._ctx.hub.sent == [
        {"type": "meetingport", "state": "live", "mic": "none"},
        {"type": "meetingport", "state": "covered", "mic": "app"},
        {"type": "meetingport", "state": "live", "mic": "none"},
    ]
    await skill.close()


async def test_back_when_he_was_already_muted_says_so_and_leaves_him_muted():
    skill, mixer = make(FakeMixer({"chrome.exe:10": True}))
    await skill.start()
    await skill.cover()
    assert await skill.back() == SAID_BACK_MUTED
    skill.after_turn(turn(skill))
    await asyncio.sleep(0.05)
    assert mixer.sessions["chrome.exe:10"] is True and mixer.calls == []
    await skill.close()


async def test_the_mic_comes_back_even_if_the_reply_never_finishes(monkeypatch):
    monkeypatch.setattr("arvex.skills.meetingport.SPOKEN_WAIT", 0.05)
    skill, mixer = make()
    await skill.start()
    await skill.cover()
    await skill.back()
    await wait_for(lambda: mixer.sessions["chrome.exe:10"] is False)
    await skill.close()


async def test_covered_again_before_the_reply_ends_keeps_the_mic_muted():
    skill, mixer = make()
    await skill.start()
    await skill.cover()
    await skill.back()
    await skill.cover()
    skill.after_turn(turn(skill))
    await asyncio.sleep(0.05)
    assert mixer.sessions["chrome.exe:10"] is True
    await skill.back()
    skill.after_turn(turn(skill))
    await wait_for(lambda: mixer.sessions["chrome.exe:10"] is False)
    await skill.close()


async def test_another_skills_turn_doesnt_bring_the_mic_back(monkeypatch):
    monkeypatch.setattr("arvex.skills.meetingport.SPOKEN_WAIT", 5.0)
    skill, mixer = make()
    await skill.start()
    await skill.cover()
    await skill.back()
    skill.after_turn(Turn("what time is it", "Nine.", (), "voice", "brain"))
    await asyncio.sleep(0.05)
    assert mixer.sessions["chrome.exe:10"] is True
    await skill.close()


async def test_endpoint_fallback_says_to_use_the_hotkey():
    skill, mixer = make(FakeMixer(devices={"mic": False}, fail_apps=True))
    await skill.start()
    assert await skill.cover() == SAID_COVER_ENDPOINT
    assert mixer.devices == {"mic": True}
    assert skill._ctx.hub.sent[-1] == {"type": "meetingport", "state": "covered", "mic": "endpoint"}
    await skill.close()
    assert mixer.devices == {"mic": False}


async def test_a_mute_that_fails_says_the_mic_is_still_on():
    skill, _ = make(FakeMixer({"chrome.exe:10": False}, fail_set=True))
    await skill.start()
    assert await skill.cover() == SAID_COVER_MIC_ON
    assert skill.pump.covered  # the face still covers him
    await skill.close()


async def test_a_stuck_mute_says_the_mic_is_still_on(monkeypatch):
    monkeypatch.setattr("arvex.skills.meetingport.MIC_TIMEOUT", 0.05)
    skill, mixer = make()
    gate = asyncio.Event()
    loop = asyncio.get_running_loop()
    original = mixer.app_sessions

    def stuck(apps):
        import time

        while not gate.is_set():
            time.sleep(0.01)
        return original(apps)

    await skill.start()
    mixer.app_sessions = stuck
    try:
        assert await skill.cover() == SAID_COVER_MIC_ON
    finally:
        loop.call_soon_threadsafe(gate.set)
    await skill.close()


# -- missing parts


@pytest.mark.parametrize("error,line", [(VcamMissing("no driver"), SAID_NO_DRIVER),
                                        (WebcamMissing("no camera"), SAID_NO_WEBCAM)])
async def test_a_missing_driver_or_webcam_is_said_in_one_line_and_tried_again_next_time(error, line):
    opener = Opener(error, error)
    skill, mixer = make(opener=opener)
    await skill.start()
    assert skill.state == "unavailable"
    assert skill._ctx.hub.sent[-1] == {"type": "meetingport", "state": "unavailable", "mic": "none"}
    assert await skill.cover() == line
    assert mixer.sessions["chrome.exe:10"] is False  # nothing muted when it can't cover
    assert await skill.run(skill._ctx, "ask") == SAID_ASK_LIVE
    assert await skill.cover() == SAID_COVER  # installed or plugged in since: it opens now
    await skill.close()


async def test_a_pump_that_stopped_is_reopened_on_cover():
    opener = Opener()
    skill, _ = make(opener=opener)
    await skill.start()
    opener.pumps[0].running = False  # the driver went away
    assert await skill.cover() == SAID_COVER
    assert opener.pumps[0].closed and opener.pumps[1].covered


# -- off, on and quitting


async def test_quitting_releases_the_webcam_and_puts_the_mic_back():
    skill, mixer = make()
    await skill.start()
    await skill.cover()
    pump = skill.pump
    await skill.close()
    assert pump.closed and skill.pump is None and skill.state == "off"
    assert mixer.sessions["chrome.exe:10"] is False
    assert webcam_mod._shared is None


class SlowOpener(Opener):
    """Opens a FakePump only after `release` is set, like a webcam driver that takes its time."""

    def __init__(self):
        super().__init__()
        import threading

        self.release = threading.Event()

    def __call__(self, index):
        self.release.wait(5)
        return super().__call__(index)


async def test_quitting_while_the_camera_opens_still_releases_it():
    opener = SlowOpener()
    skill, _ = make(opener=opener)
    starting = asyncio.ensure_future(skill.start())
    skill._tasks.add(starting)
    await asyncio.sleep(0.05)
    await skill.close()
    opener.release.set()
    await wait_for(lambda: opener.pumps and opener.pumps[0].closed)
    assert skill.pump is None


async def test_an_open_that_times_out_is_released_when_it_finishes_late(monkeypatch):
    monkeypatch.setattr("arvex.skills.meetingport.OPEN_TIMEOUT", 0.05)
    opener = SlowOpener()
    skill, _ = make(opener=opener)
    assert await skill.cover() == SAID_NO_WEBCAM
    opener.release.set()
    await wait_for(lambda: opener.pumps and opener.pumps[0].closed)
    assert skill.pump is None
    await skill.close()


async def test_turning_the_meeting_camera_off_frees_the_webcam_and_on_opens_it_again():
    opener = Opener()
    skill, mixer = make(opener=opener)
    await skill.start()
    await skill.cover()
    assert await skill.run(skill._ctx, "off") == SAID_OFF
    assert opener.pumps[0].closed and skill.state == "off"
    await asyncio.sleep(0.05)
    assert mixer.sessions["chrome.exe:10"] is True  # still muted while "meeting camera off" is spoken
    skill.after_turn(turn(skill))
    await wait_for(lambda: mixer.sessions["chrome.exe:10"] is False)
    assert await skill.run(skill._ctx, "off") == SAID_ALREADY_OFF
    assert await skill.run(skill._ctx, "on") == SAID_ON
    assert skill.state == "live" and len(opener.pumps) == 2
    await skill.close()


# -- the hotkey


class FakeAssistant:
    def __init__(self, mixer, fail=False):
        self.mixer = mixer
        self.said = []
        self.fail = fail

    async def say(self, line):
        self.said.append((line, self.mixer.sessions["chrome.exe:10"]))  # was the browser muted while speaking?
        if self.fail:
            raise OSError("no face")
        return True


async def test_the_hotkey_toggles_and_speaks_before_the_mic_comes_back():
    skill, mixer = make()
    skill._ctx.assistant = FakeAssistant(mixer)
    await skill.start()
    skill._on_hotkey()
    await wait_for(lambda: skill.state == "covered" and skill._ctx.assistant.said)
    skill._on_hotkey()
    await wait_for(lambda: mixer.sessions["chrome.exe:10"] is False)
    assert skill._ctx.assistant.said == [(SAID_COVER, True), (SAID_BACK, True)]  # both said with the browser muted
    await skill.close()


class FlakyUnmuteMixer(FakeMixer):
    """Mutes fine, then the next `fails` unmutes raise, like a stuck COM call."""

    def __init__(self, fails):
        super().__init__({"chrome.exe:10": False})
        self.fails = fails

    def set_app_mute(self, key, muted):
        if not muted and self.fails > 0:
            self.fails -= 1
            raise OSError("COM error")
        super().set_app_mute(key, muted)


async def test_an_unmute_that_fails_once_is_tried_again(monkeypatch):
    monkeypatch.setattr("arvex.skills.meetingport.MIC_RETRY_WAIT", 0)
    mixer = FlakyUnmuteMixer(fails=1)
    skill, _ = make(mixer)
    skill._ctx.assistant = FakeAssistant(mixer)
    await skill.start()
    await skill.cover()
    await skill.back()
    skill.after_turn(turn(skill))
    await skill._restore
    assert mixer.sessions["chrome.exe:10"] is False
    assert not skill.mic_stuck and skill._ctx.assistant.said == []
    await skill.close()


async def test_an_unmute_that_keeps_failing_is_said_and_the_hotkey_tries_again(monkeypatch):
    monkeypatch.setattr("arvex.skills.meetingport.MIC_RETRY_WAIT", 0)
    mixer = FlakyUnmuteMixer(fails=2)
    skill, _ = make(mixer)
    skill._ctx.assistant = FakeAssistant(mixer)
    await skill.start()
    await skill.cover()
    await skill.back()
    skill.after_turn(turn(skill))
    await wait_for(lambda: skill._ctx.assistant.said)
    assert skill._ctx.assistant.said == [(SAID_MIC_STUCK, True)]
    assert skill.mic_stuck and skill.state == "live"
    assert await skill.run(skill._ctx, "ask") == SAID_ASK_LIVE_MUTED
    assert skill.match("I'm back") == "back"  # he can say it again too

    skill._on_hotkey()  # tries the mic again rather than covering him
    await wait_for(lambda: not skill.mic_stuck)
    assert mixer.sessions["chrome.exe:10"] is False
    assert skill.state == "live" and not skill.pump.covered
    assert skill._ctx.assistant.said[-1] == (SAID_BACK, True)
    assert await skill.run(skill._ctx, "ask") == SAID_ASK_LIVE
    await skill.close()


async def test_an_unmute_that_times_out_is_said(monkeypatch):
    monkeypatch.setattr("arvex.skills.meetingport.MIC_RETRY_WAIT", 0)
    monkeypatch.setattr("arvex.skills.meetingport.MIC_TIMEOUT", 0.05)
    skill, mixer = make()
    skill._ctx.assistant = FakeAssistant(mixer)
    await skill.start()
    await skill.cover()
    await skill.back()

    def slow():
        import time

        time.sleep(0.2)
        return True

    skill.mic.restore = slow
    skill.after_turn(turn(skill))
    await wait_for(lambda: skill._ctx.assistant.said)
    assert skill._ctx.assistant.said == [(SAID_MIC_STUCK, True)] and skill.mic_stuck
    await asyncio.sleep(0.3)  # let the slow calls finish before closing
    await skill.close()


async def test_the_hotkey_still_switches_when_the_line_cant_be_spoken():
    skill, mixer = make()
    skill._ctx.assistant = FakeAssistant(mixer, fail=True)
    await skill.start()
    await skill.toggle()
    assert skill.state == "covered"
    await skill.toggle()
    await wait_for(lambda: mixer.sessions["chrome.exe:10"] is False)
    assert skill.state == "live"
    await skill.close()


# -- in the assistant


async def test_cover_me_is_answered_without_claude(running):  # noqa: F811
    hub, brain = RecordingHub(), FakeBrain()
    skill, mixer = make()
    await skill.start()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, skills=[skill]))
    assistant.ask("ARVEX, cover me")
    await wait_for(lambda: any(m["text"] == SAID_COVER for m in hub.of_type("speak")))
    assert brain.prompts == [] and skill.state == "covered"
    assistant.ask("I'm back")
    await wait_for(lambda: mixer.sessions["chrome.exe:10"] is False)  # after the reply, through after_turn
    assert any(m["text"] == SAID_BACK for m in hub.of_type("speak"))
    assert brain.prompts == []
    await skill.close()


async def test_im_back_while_asleep_and_covered_goes_to_the_skill(running):  # noqa: F811
    hub, brain = RecordingHub(), FakeBrain()
    skill, _ = make()
    await skill.start()
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, skills=[skill]))
    await skill.cover()
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assistant.events.put_nowait(Event("wake", "I'm back"))
    await wait_for(lambda: any(m["text"] == SAID_BACK for m in hub.of_type("speak")))
    assert skill.state == "live" and brain.prompts == []
    await skill.close()


async def test_im_back_while_asleep_and_live_still_just_wakes_it(running):  # noqa: F811
    hub, brain = RecordingHub(), FakeBrain()
    skill, _ = make()
    await skill.start()
    assistant = running(Assistant(hub, brain, FakeSynth(), FakeTranscriber([]), FakeMic(), follow_up_seconds=0,
                                  skills=[skill]))
    assistant.ask("go to sleep")
    await wait_for(lambda: hub.states()[-1:] == ["sleeping"])
    assistant.events.put_nowait(Event("wake", "I'm back"))
    await wait_for(lambda: hub.states()[-1:] == ["listening"])
    assert brain.prompts == [] and not any(m["text"] == SAID_ALREADY_LIVE for m in hub.of_type("speak"))
    await skill.close()

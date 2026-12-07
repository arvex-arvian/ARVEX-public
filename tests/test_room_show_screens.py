"""The room show with its screens (#1719 part C1): the face cue on waking, the quiet solo check, stopping the
sand, and the skill's cue and stop. Fakes only."""

import asyncio
import time
from types import SimpleNamespace

from arvex.monitors import Monitor
from arvex.screens import STEP_MS, ScreenPlan, Screens, face_emitter
from arvex.skills import SkillContext
from arvex.skills._show_link import PeerCheck
from arvex.skills._show_room import START_IN_MS
from arvex.skills.desk import STOPPED
from arvex.skills.room_show import RoomShowSkill

from .test_room_show import FakeDesk, FakeScreens, make


def with_cue(screens=None):
    cues: list[float] = []

    async def cue(seconds: float) -> None:
        cues.append(seconds)

    show, screens, lights, desk, pushed = make(screens)
    show._cue = cue
    return show, screens, cues, pushed


async def test_waking_cues_the_face_with_the_sands_arrival():
    show, _, cues, _ = with_cue()
    await show.wake("wake")
    assert cues == [5.0]  # FakeScreens.play: 5 s until the face


async def test_start_up_cues_the_waiting_face_and_sleep_sends_none():
    show, _, cues, _ = with_cue()
    await show.wake("start")
    assert cues == [5.0]  # 24 Nov: the face comes last, when the sand reaches it
    await show.sleep()
    assert cues == [5.0]


async def test_failed_screens_still_tell_the_waking_face_to_form_now():
    class Failing(FakeScreens):
        async def play(self, show, start_in_ms, solo):
            raise OSError("no python")

    show, _, cues, _ = with_cue(Failing())
    await show.wake("wake")
    assert cues == [0.0]  # never left waiting for sand that won't come


async def test_a_known_solo_check_is_logged_not_pushed():
    show, screens, _, pushed = with_cue(FakeScreens(PeerCheck(False, "follower link not built yet", push=False)))
    await show.wake("wake")
    assert screens.plays == [("wake", START_IN_MS, True)] and pushed == []


async def test_stop_ends_the_sand():
    show, screens, _, _ = with_cue()
    await show.wake("wake")
    assert screens.busy()
    await show.stop()
    assert screens.stops == 1 and not screens.busy()


def skill_with(screens=None):
    skill = RoomShowSkill(show=make(screens or FakeScreens(), desk=FakeDesk())[0])
    skill.settings.scenes = True
    return skill


async def test_any_stop_while_the_sand_plays_ends_it_and_says_nothing_new(tmp_path):
    skill = skill_with()
    skill.settings_file = tmp_path / "room_show.json"
    await skill.show.wake("wake")
    assert await skill.stop_now("what time is it") is None and skill.show.screens.busy()  # not a stop
    assert await skill.stop_now("stop") is None  # the usual stop still does what it did
    assert skill.show.screens.stops == 1 and not skill.show.screens.busy()


async def test_a_plain_stop_with_no_sand_playing_leaves_the_screens_alone():
    skill = skill_with()
    assert await skill.stop_now("stop") is None
    assert skill.show.screens.stops == 0


async def test_a_stop_halts_the_desk_before_it_ends_the_sand():
    order = []

    class Desk(FakeDesk):
        async def halt(self):
            order.append("desk")
            return True

    class Sand(FakeScreens):
        async def stop(self):
            order.append("screens")

    show = make(Sand(), desk=Desk(hang=True), desk_on=True)[0]
    skill = RoomShowSkill(show=show)
    show.wake("wake")
    await asyncio.sleep(0.1)  # Windows timers tick every 15 ms: the sand must really be playing
    assert await skill.stop_now("stop") == STOPPED
    assert order == ["desk", "screens"]  # the desk's /stop never waits on closing windows
    await show.stop()


async def test_the_stop_button_ends_the_sand():
    skill = skill_with()
    await skill.show.wake("wake")
    await skill.stop_now(None)
    assert skill.show.screens.stops == 1


class Hub:
    def __init__(self):
        self.sent = []

    async def broadcast(self, message):
        self.sent.append(message)


def face_screens():
    face = Monitor(2, 1907, -1707, 3440, 1440)
    return Screens("http://127.0.0.1:8765", ScreenPlan(face, ()), lambda *a: None), face


async def test_the_skill_cues_the_face_with_the_existing_sand_message():
    hub, (screens, face) = Hub(), face_screens()
    skill = RoomShowSkill()
    skill._ctx = SkillContext(hub=hub, assistant=SimpleNamespace(screens=screens))
    before = time.time() * 1000
    await skill._cue(7.2)
    msg = hub.sent[0]
    assert msg["type"] == "sand" and msg["rect"] == [face.x, face.y, face.width, face.height]
    assert before + 7199 <= msg["to"] <= time.time() * 1000 + 7201 and msg["from"] == msg["to"] - STEP_MS
    assert msg["route"][-1] == list(face_emitter(face))  # the stream ends in the head, where the face forms
    await skill._cue(0.0)
    assert hub.sent[1] == {"type": "sand"}  # form now


def test_face_cue_needs_a_face():
    assert Screens("", ScreenPlan(None, ()), lambda *a: None).face_cue(1000) is None
    screens, face = face_screens()
    cue = screens.face_cue(10_000)
    assert len(cue["route"]) == 3 and all(face.y <= y <= face.y + face.height for _, y in cue["route"])

"""Air Control skill (#1209): the voice matcher, tiers, settings and turning it on, with a fake worker.
No webcam, mediapipe, mouse or microphone. The stop paths are in test_skill_air_control_stops.py."""

import pytest

from arvex.aircontrol import AirSetupError
from arvex.skills import SkillContext, discover
from arvex.skills._air_control_words import ANNOUNCE, CAMERA_OFF, SETUP, SETUP_LINES
from arvex.skills.air_control import AirControlSkill
from arvex.skills.camera import CameraSkill
from arvex.tools import Tier

from .air_control_fakes import FakeAssistant, FakeHub, FakeWorker, settle, wait_until


@pytest.fixture(autouse=True)
def fresh_workers():
    FakeWorker.instances = []


def build(camera_on=True, fail=None, enabled=True):
    camera = CameraSkill()
    camera.prefs.enabled = camera_on
    hub = FakeHub()
    assistant = FakeAssistant([camera])
    ctx = SkillContext(hub=hub, assistant=assistant)
    skill = AirControlSkill(factory=lambda *a: FakeWorker(*a, fail=fail), desktop=lambda: None)
    skill._enabled = enabled
    skill.arm_wait = 0.5
    assistant.skills.append(skill)
    return skill, ctx, camera.prefs, hub, assistant


@pytest.mark.parametrize("text,wanted", [
    ("Turn air control on", "on"), ("ARVEX, turn air control on.", "on"), ("start air control", "on"),
    ("turn the air control on", "on"), ("turn air control off", "off"), ("stop air control", "off"),
    ("air control off", "off"), ("pause air control", "pause"), ("resume air control", "resume"),
    ("Is air control on?", "ask"), ("is air control running", "ask"),
    # near misses: left to Claude
    ("turn the air conditioning on", None), ("what is air control", None),
    ("turn air control on and open chrome", None), ("how does air control work", None),
    ("turn the camera on", None), ("air traffic control", None), ("", None),
])
def test_match(text, wanted):
    assert AirControlSkill().match(text) == wanted


def test_the_skill_is_found_and_gives_claude_no_tool():
    assert AirControlSkill in discover()
    assert AirControlSkill().tools() == []


def test_only_the_owners_voice_starts_or_resumes_it():
    skill = AirControlSkill()
    assert skill.tier_for("on") is Tier.CONFIRM and skill.tier_for("resume") is Tier.CONFIRM
    for request in ("off", "pause", "ask"):
        assert skill.tier_for(request) is Tier.SAFE
    assert skill.guest_ok is False


def test_setup_reads_the_settings(monkeypatch):
    monkeypatch.setenv("ARVEX_AIR_CONTROL", "false")
    monkeypatch.setenv("ARVEX_AIR_CONTROL_MODEL", "x/hand.task")
    skill = AirControlSkill()
    assert skill.setup(SkillContext()) is True
    assert skill._enabled is False and str(skill._model).replace("\\", "/") == "x/hand.task"


async def test_fresh_start_is_off_and_nothing_is_opened():
    skill, ctx, prefs, hub, assistant = build()
    assert await skill.run(ctx, "ask") == "No, air control is off."
    assert FakeWorker.instances == [] and hub.sent == []


async def test_camera_off_says_so_and_starts_nothing():
    skill, ctx, prefs, hub, assistant = build(camera_on=False)
    assert await skill.run(ctx, "on") == CAMERA_OFF
    assert FakeWorker.instances == [] and prefs.busy == ""


async def test_no_camera_skill_at_all_also_starts_nothing():
    skill, ctx, prefs, hub, assistant = build()
    ctx.assistant.skills = [skill]
    assert await skill.run(ctx, "on") == CAMERA_OFF


async def test_after_the_stop_hotkey_it_stays_off_until_tools_resume():
    skill, ctx, prefs, hub, assistant = build()
    assistant.pause.pause()
    assert await skill.run(ctx, "on") == "Tools are paused."
    assert FakeWorker.instances == [] and prefs.busy == ""


async def test_setting_off_says_it_is_turned_off():
    skill, ctx, *_ = build(enabled=False)
    assert "turned off" in await skill.run(ctx, "on")
    assert FakeWorker.instances == []


async def test_on_announces_first_and_takes_the_mouse_only_after_speech():
    skill, ctx, prefs, hub, assistant = build()
    skill.arm_wait = 5.0
    assert await skill.run(ctx, "on") == ANNOUNCE
    worker = FakeWorker.instances[0]
    assert prefs.busy == "air control"  # look_through_camera is told the camera is taken
    await wait_until(lambda: {"type": "air", "mode": "warming"} in hub.sent)  # the pill goes up before arming
    await settle()
    assert not worker.armed  # the announcement hasn't started yet
    hub.state = "speaking"
    await settle()
    assert not worker.armed  # nor finished
    hub.state = "idle"
    assert await wait_until(lambda: worker.armed)
    assert await wait_until(lambda: {"type": "air", "mode": "active"} in hub.sent)
    assert hub.air == {"type": "air", "mode": "active"}


async def test_an_announcement_never_heard_still_arms_after_the_cap():
    skill, ctx, *_ = build()
    await skill.run(ctx, "on")
    assert await wait_until(lambda: FakeWorker.instances[0].armed)


async def test_a_stop_before_the_announcement_ends_never_arms():
    skill, ctx, prefs, hub, assistant = build()
    await skill.run(ctx, "on")
    FakeWorker.instances[0].stop("kill")
    await settle(40)
    assert not FakeWorker.instances[0].armed


@pytest.mark.parametrize("kind,line", [("deps", SETUP), ("model", SETUP), ("camera", SETUP_LINES["camera"]),
                                       ("desktop", SETUP_LINES["desktop"])])
async def test_setup_problems_get_a_clear_line_and_no_crash(kind, line):
    skill, ctx, prefs, hub, assistant = build(fail=AirSetupError(kind))
    assert await skill.run(ctx, "on") == line
    assert prefs.busy == ""  # the camera isn't left marked busy
    assert await skill.run(ctx, "ask") == "No, air control is off."


async def test_an_unexpected_start_error_is_a_spoken_line_not_a_crash():
    skill, ctx, prefs, hub, assistant = build(fail=OSError("driver"))
    assert await skill.run(ctx, "on") == SETUP_LINES["camera"]
    assert prefs.busy == ""


async def test_on_twice_says_already_on_and_starts_one_worker():
    skill, ctx, *_ = build()
    await skill.run(ctx, "on")
    assert "already on" in await skill.run(ctx, "on")
    assert len(FakeWorker.instances) == 1

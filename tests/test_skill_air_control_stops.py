"""Air Control skill (#1209): every stop path, pause/resume, status, the camera tool's "busy" and the face's
hello, with a fake worker. No webcam, mediapipe, mouse or microphone."""

import pytest

from arvex.skills._air_control_words import ANNOUNCE, HAND_BACK
from arvex.tools import ToolContext
from arvex.tools.camera import CAMERA_OFF, CameraPrefs, CameraTool

from .air_control_fakes import FakeWorker, settle, wait_until
from .test_skill_air_control import build


@pytest.fixture(autouse=True)
def fresh_workers():
    FakeWorker.instances = []


async def test_voice_off_hands_back_once_and_frees_the_camera():
    skill, ctx, prefs, hub, assistant = build()
    await skill.run(ctx, "on")
    assert await skill.run(ctx, "off") == HAND_BACK
    await settle()
    assert FakeWorker.instances[0].stops == ["voice"]
    assert prefs.busy == "" and hub.air is None and hub.sent[-1] == {"type": "air", "mode": "off"}
    assert assistant.said == []  # the reply already said it
    assert await skill.run(ctx, "ask") == "No, air control is off."
    assert await skill.run(ctx, "off") == "Air control is already off."


async def test_a_late_off_from_an_earlier_session_leaves_the_new_one_alone():
    skill, ctx, prefs, hub, assistant = build()
    await skill.run(ctx, "on")
    old = FakeWorker.instances[0]
    old.running = False  # its thread ended, but its "off" hasn't arrived yet
    assert await skill.run(ctx, "on") == ANNOUNCE
    old.on_change("off", "voice")
    await settle()
    assert prefs.busy == "air control" and hub.air is not None
    assert await skill.run(ctx, "ask") == "Yes, air control is on."
    assert await skill.run(ctx, "off") == HAND_BACK
    assert FakeWorker.instances[1].stops == ["voice"]


@pytest.mark.parametrize("reason", ["kill", "locked", "camera", "blocked", "error", "camera lost"])
async def test_any_other_stop_says_the_hand_back_line_by_itself(reason):
    skill, ctx, prefs, hub, assistant = build()
    await skill.run(ctx, "on")
    FakeWorker.instances[0].stop(reason)
    assert await wait_until(lambda: assistant.said == [HAND_BACK])
    assert prefs.busy == "" and hub.air is None and hub.sent[-1] == {"type": "air", "mode": "off"}


async def test_quitting_stops_the_worker_and_still_hands_back():
    skill, ctx, prefs, hub, assistant = build()
    await skill.run(ctx, "on")
    await skill.close()
    await settle()
    assert FakeWorker.instances[0].stops == ["quit"] and assistant.said == [HAND_BACK] and prefs.busy == ""


async def test_quitting_when_the_line_cant_be_spoken_does_not_hang(monkeypatch):
    from arvex.skills import air_control

    skill, ctx, prefs, hub, assistant = build()
    await skill.run(ctx, "on")

    async def never(line):
        await settle(1000)

    assistant.say = never
    monkeypatch.setattr(air_control, "QUIT_SAY_SECONDS", 0.05)
    await skill.close()
    assert FakeWorker.instances[0].stops == ["quit"]


async def test_close_without_a_session_is_quiet():
    skill, ctx, prefs, hub, assistant = build()
    await skill.close()
    assert assistant.said == []


async def test_the_workers_stop_check_follows_the_camera_switch_and_the_kill_switch():
    skill, ctx, prefs, hub, assistant = build()
    await skill.run(ctx, "on")
    check = FakeWorker.instances[0].should_run
    assert check() is None
    assistant.pause.pause()
    assert check() == "kill"
    assistant.pause.resume()
    prefs.enabled = False  # "turn the camera off"
    assert check() == "camera"


async def test_pause_resume_and_status():
    skill, ctx, prefs, hub, assistant = build()
    await skill.run(ctx, "on")
    worker = FakeWorker.instances[0]
    assert await skill.run(ctx, "ask") == "Yes, air control is on."
    assert "paused" in await skill.run(ctx, "pause") and worker.paused
    assert await skill.run(ctx, "ask") == "Yes, air control is paused."
    assert await skill.run(ctx, "resume") == "Air control back on." and not worker.paused


async def test_pause_and_resume_while_off_do_nothing():
    skill, ctx, *_ = build()
    assert await skill.run(ctx, "pause") == "Air control is off."
    assert "turn air control on" in await skill.run(ctx, "resume")
    assert FakeWorker.instances == []


async def test_a_fist_pause_is_spoken_and_shown():
    skill, ctx, prefs, hub, assistant = build()
    await skill.run(ctx, "on")
    FakeWorker.instances[0].on_change("paused", "fist")
    assert await wait_until(lambda: assistant.said and "paused" in assistant.said[0])
    assert hub.air == {"type": "air", "mode": "paused"}


class NeverOpen:
    def grab(self):
        raise AssertionError("must not open the camera")


async def test_look_through_camera_says_busy_while_air_control_has_the_camera():
    result = await CameraTool(NeverOpen(), CameraPrefs(enabled=True, busy="air control")).run({}, ToolContext())
    assert not result.ok and "busy with air control" in result.text


async def test_camera_off_still_wins_over_busy():
    result = await CameraTool(NeverOpen(), CameraPrefs(enabled=False, busy="air control")).run({}, ToolContext())
    assert result.text == CAMERA_OFF


async def test_a_reconnecting_face_gets_the_pill_back():
    from aiohttp.test_utils import TestClient, TestServer

    from arvex.hub import UIHub
    from arvex.server import create_app

    hub = UIHub()
    async with TestClient(TestServer(create_app(hub))) as client:
        ws = await client.ws_connect("/ws")
        assert "air" not in await ws.receive_json()  # off: nothing to show
        await ws.close()
        hub.air = {"type": "air", "mode": "paused"}
        ws = await client.ws_connect("/ws")
        assert (await ws.receive_json())["air"] == {"type": "air", "mode": "paused"}
        await ws.close()

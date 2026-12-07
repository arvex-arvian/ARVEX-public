"""Webcam vision (#97), with a fake camera: no camera, ffmpeg, microphone or API key."""

import datetime as dt
import io
import subprocess
from types import SimpleNamespace

import pytest

from arvex.brain import Brain
from arvex.skills import SkillContext, discover
from arvex.skills.camera import CameraSkill
from arvex.tools import ToolContext, ToolRegistry
from arvex.tools.camera import (
    CAMERA_FAILED,
    CAMERA_OFF,
    CameraError,
    CameraPrefs,
    CameraTool,
    FfmpegCamera,
    parse_video_devices,
)

from .fakes import FakeClient, tool_round, tool_use

NOW = dt.datetime(2026, 10, 25, 9, 30)
JPEG = b"\xff\xd8fake-jpeg\xff\xd9"


class FakeCamera:
    def __init__(self, error=None):
        self.error = error
        self.calls = 0

    def grab(self):
        self.calls += 1
        if self.error:
            raise self.error
        return JPEG


def build(camera, enabled, replies=()):
    registry = ToolRegistry()
    registry.register(CameraTool(camera, CameraPrefs(enabled)))
    events = []

    async def notify(message):
        events.append(message)

    client = FakeClient(list(replies))
    return client, Brain(client, model="claude-opus-5-5", tools=registry, notify=notify), events


async def ask(brain, text="what am I holding?"):
    return "".join([d async for d in brain.reply(text, now=NOW)])


async def test_off_means_the_camera_is_never_opened():
    camera = FakeCamera()
    _, brain, events = build(camera, False, [tool_round(tool_use("t1", "look_through_camera")), ["It's off."]])
    await ask(brain)
    assert camera.calls == 0
    assert events == []


async def test_off_tells_how_to_turn_it_on():
    result = await CameraTool(FakeCamera(), CameraPrefs(False)).run({}, ToolContext())
    assert result.text == CAMERA_OFF and not result.ok and not result.images


async def test_on_takes_exactly_one_photo_per_call_and_flashes_the_face():
    camera = FakeCamera()
    _, brain, events = build(camera, True, [tool_round(tool_use("t1", "look_through_camera")), ["A mug."]])
    assert await ask(brain) == "A mug."
    assert camera.calls == 1
    assert events == [{"type": "capture", "source": "camera"}]


async def test_photo_is_not_kept_in_history():
    camera = FakeCamera()
    client, brain, _ = build(camera, True, [tool_round(tool_use("t1", "look_through_camera")), ["A mug."],
                                            ["Hi."]])
    await ask(brain)
    await ask(brain, "hello")
    assert camera.calls == 1
    assert "image" not in repr(client.requests[-1]["messages"])


async def test_a_failed_capture_says_one_short_sentence_and_does_not_flash():
    events = []

    async def notify(message):
        events.append(message)

    tool = CameraTool(FakeCamera(CameraError("busy")), CameraPrefs(True))
    result = await tool.run({}, ToolContext(notify=notify))
    assert result.text == CAMERA_FAILED and not result.ok and not result.images
    assert events == []


async def test_cancelled_before_the_grab_never_opens_the_camera():
    camera = FakeCamera()
    ctx = ToolContext()
    ctx.cancelled.set()
    result = await CameraTool(camera, CameraPrefs(True)).run({}, ctx)
    assert camera.calls == 0 and not result.ok


async def test_cancelled_during_the_grab_sends_no_flash_and_no_photo():
    events = []

    async def notify(message):
        events.append(message)

    ctx = ToolContext(notify=notify)

    class Slow(FakeCamera):
        def grab(self):
            ctx.cancelled.set()  # the brain timed out while the camera was working
            return super().grab()

    result = await CameraTool(Slow(), CameraPrefs(True)).run({}, ctx)
    assert not result.ok and not result.images and events == []


async def test_a_face_that_fails_to_hear_the_flash_does_not_lose_the_photo():
    async def broken(message):
        raise RuntimeError("socket closed")

    result = await CameraTool(FakeCamera(), CameraPrefs(True)).run({}, ToolContext(notify=broken))
    assert result.ok and len(result.images) == 1


# ---- the skill: voice toggle ----

def make_skill():
    skill = CameraSkill()
    skill.setup(SkillContext())
    return skill


@pytest.mark.parametrize("text, wanted", [
    ("turn the camera on", "on"), ("Arvex, turn the camera on please.", "on"), ("camera on", "on"),
    ("switch the camera on", "on"), ("turn the camera off", "off"), ("camera off", "off"),
    ("is the camera on?", "ask"), ("is the camera on", "ask"),
    ("what can the camera see", None), ("turn the camera on and tell me what I'm holding", None),
    ("what am I holding?", None), ("turn the volume on", None),
])
def test_match(text, wanted):
    assert CameraSkill().match(text) == wanted


def test_off_by_default_and_the_tool_is_registered_anyway(monkeypatch):
    monkeypatch.delenv("ARVEX_WEBCAM", raising=False)
    skill = make_skill()
    assert skill.prefs.enabled is False
    assert [t.name for t in skill.tools()] == ["look_through_camera"]


def test_setting_and_index_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("ARVEX_WEBCAM", "true")
    monkeypatch.setenv("ARVEX_WEBCAM_INDEX", "2")
    skill = make_skill()
    assert skill.prefs.enabled is True and skill.prefs.index == 2


async def test_voice_toggle_changes_the_tool_and_confirms_out_loud(monkeypatch):
    monkeypatch.delenv("ARVEX_WEBCAM", raising=False)
    skill = make_skill()
    tool = skill.tools()[0]
    ctx = SkillContext()
    assert await skill.run(ctx, "ask") == "No, it's off."
    assert await skill.run(ctx, "on") == "Camera on. I'll only look when you ask."
    assert tool.prefs.enabled is True
    assert await skill.run(ctx, "on") == "It's already on."
    assert await skill.run(ctx, "ask") == "Yes, it's on."
    assert await skill.run(ctx, "off") == "Camera off."
    assert tool.prefs.enabled is False
    assert await skill.run(ctx, "off") == "It's already off."


def test_claude_has_no_tool_that_turns_the_camera_on():
    assert {t.name for t in CameraSkill().tools()} == {"look_through_camera"}


def test_arvex_finds_the_camera_skill():
    assert CameraSkill in discover()


# ---- the real capture, with ffmpeg faked ----

LISTING = (
    '[dshow @ 000001] DirectShow video devices (some may be both video and audio devices)\n'
    '[dshow @ 000001]  "Integrated Camera" (video)\n'
    '[dshow @ 000001]     Alternative name "@device_pnp_1"\n'
    '[dshow @ 000001]  "Caméra USB" (video)\n'
    '[dshow @ 000001] DirectShow audio devices\n'
    '[dshow @ 000001]  "Microphone (Realtek)" (audio)\n'
)


def jpeg_of(size=(320, 240)):
    Image = pytest.importorskip("PIL.Image")  # Pillow is a runtime requirement; skip where it isn't installed
    out = io.BytesIO()
    Image.new("RGB", size, "gray").save(out, "JPEG")
    return out.getvalue()


def test_parse_video_devices_keeps_video_only_in_order():
    assert parse_video_devices(LISTING) == ["Integrated Camera", "Caméra USB"]
    assert parse_video_devices("") == []


def fake_ffmpeg(monkeypatch, listing=LISTING, frame=None, code=0, timeout=False):
    seen = []

    def fake_run(cmd, **kwargs):
        seen.append(cmd)
        assert kwargs.get("timeout") and not kwargs.get("shell")
        if timeout:
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
        if "-list_devices" in cmd:
            return SimpleNamespace(returncode=1, stdout=b"", stderr=listing.encode())
        return SimpleNamespace(returncode=code, stdout=jpeg_of() if frame is None else frame, stderr=b"")

    monkeypatch.setattr("arvex.voices.ffmpeg_path", lambda: "ffmpeg")
    monkeypatch.setattr(subprocess, "run", fake_run)
    return seen


def test_ffmpeg_camera_picks_the_indexed_device_and_returns_a_jpeg(monkeypatch):
    seen = fake_ffmpeg(monkeypatch)
    assert FfmpegCamera(index=1).grab().startswith(b"\xff\xd8")
    assert "video=Caméra USB" in seen[-1]


def test_ffmpeg_camera_shrinks_a_portrait_photo_to_1568(monkeypatch):
    Image = pytest.importorskip("PIL.Image")
    fake_ffmpeg(monkeypatch, frame=jpeg_of((1000, 3000)))
    assert max(Image.open(io.BytesIO(FfmpegCamera().grab())).size) <= 1568


@pytest.mark.parametrize("kwargs", [
    {"listing": ""}, {"code": 1}, {"frame": b""}, {"timeout": True}, {"frame": b"not an image"},
])
def test_ffmpeg_camera_reports_every_failure_as_camera_error(monkeypatch, kwargs):
    fake_ffmpeg(monkeypatch, **kwargs)
    with pytest.raises(CameraError):
        FfmpegCamera().grab()


def test_ffmpeg_camera_index_out_of_range_is_camera_error(monkeypatch):
    fake_ffmpeg(monkeypatch)
    with pytest.raises(CameraError):
        FfmpegCamera(index=5).grab()


def test_missing_ffmpeg_is_camera_error(monkeypatch):
    monkeypatch.setattr("arvex.voices.ffmpeg_path", lambda: None)
    with pytest.raises(CameraError):
        FfmpegCamera().grab()

"""Meetingport's parts (#1473): the face, the frame pump, the webcam stream and the mic guard.

Fakes only: no webcam, virtual camera driver, ffmpeg, microphone or Windows.
"""

import json
import queue
import subprocess

import numpy as np
import pytest

from arvex.meetingport import webcam as webcam_mod
from arvex.meetingport.face import TOKENS, FaceRenderer
from arvex.meetingport.mic import MicGuard, MuteResult, NoMixer
from arvex.meetingport.pump import FADE_FRAMES, FramePump
from arvex.meetingport.webcam import HEIGHT, WIDTH, FfmpegStream, WebcamMissing, ffmpeg_args
from arvex.tools.camera import CameraError, FfmpegCamera

W, H = 64, 48  # small frames keep the pump tests quick


def solid(value, w=W, h=H):
    return np.full((h, w, 3), value, np.uint8)


# -- the face


@pytest.fixture(scope="module")
def face():
    return FaceRenderer(1280, 720)


def test_the_face_fills_a_720p_frame_and_never_goes_black_or_full_white(face):
    frame = face.frame(1.0)
    assert frame.shape == (720, 1280, 3) and frame.dtype == np.uint8
    assert frame.max() <= TOKENS["cap"]  # values stuck at 255 smear under compression
    assert frame.min(axis=2).min() >= 1  # the background is never pure black, so the codec doesn't band


def test_the_face_is_animated_not_a_still_frame(face):
    assert not np.array_equal(face.frame(0.0), face.frame(1.0))


def test_the_face_starts_at_its_breathing_low_and_breathes_up(face):
    cy = int((TOKENS["center"][1] + TOKENS["core"]["y"] * TOKENS["head"]) * 720)
    core_at = lambda t: int(face.frame(t)[cy - 4:cy + 4, 636:644].astype(int).sum())  # noqa: E731
    assert core_at(0.0) < core_at(TOKENS["breath"] / 2)


def test_the_face_draws_15_times_a_second_and_sends_each_drawing_twice():
    renderer = FaceRenderer(160, 96)
    first = renderer.frame(1.0)
    assert renderer.frame(1.0 + 0.5 / 15) is first
    assert renderer.frame(1.0 + 1.5 / 15) is not first


def test_a_slow_pc_draws_half_the_dots():
    ticks = iter(range(0, 10_000, 1))
    renderer = FaceRenderer(160, 96, clock=lambda: next(ticks) * 0.03)  # every drawing "takes" 30 ms
    for k in range(29):
        renderer.frame(k / 15)
    assert renderer.keep == 1
    renderer.frame(29 / 15)
    assert renderer.keep == 2


def test_the_face_size_must_suit_the_half_size_drawing():
    with pytest.raises(ValueError):
        FaceRenderer(1281, 720)


# -- the frame pump


class FakeSource:
    def __init__(self, frame=None):
        self.frame = solid(200) if frame is None else frame
        self.closed = False

    def latest(self):
        return self.frame

    def close(self):
        self.closed = True


class FakeFace:
    def __init__(self):
        self.times = []

    def frame(self, t):
        self.times.append(t)
        return solid(0)


class FakeVcam:
    def __init__(self, fail_after=None, close_error=None):
        self.sent = []
        self.fail_after = fail_after
        self.close_error = close_error
        self.closed = False

    def send(self, frame):
        if self.fail_after is not None and len(self.sent) >= self.fail_after:
            raise RuntimeError("driver went away")
        self.sent.append(frame)

    def sleep_until_next_frame(self):
        import time

        time.sleep(0.001)

    def close(self):
        self.closed = True
        if self.close_error:
            raise self.close_error


def test_live_passes_the_webcam_straight_through_and_never_draws_the_face():
    source, face = FakeSource(), FakeFace()
    pump = FramePump(source, face, FakeVcam())
    for _ in range(5):
        assert pump.step() is source.frame
    assert face.times == []


def test_cover_crossfades_to_the_face_in_9_frames_with_no_black_or_white_flash():
    pump = FramePump(FakeSource(solid(200)), FakeFace(), FakeVcam())
    pump.set_covered(True)
    levels = [int(pump.step()[0, 0, 0]) for _ in range(FADE_FRAMES)]
    assert levels[-1] == 0  # the face (solid 0 in the fake) after 9 frames: 300 ms at 30 fps
    assert all(a >= b for a, b in zip(levels, levels[1:], strict=False))  # a steady fade, never a jump
    assert 0 < levels[FADE_FRAMES // 2] < 200  # a real blend midway
    assert levels[0] > 150  # starts near the webcam: no black flash on the first frame


def test_back_crossfades_to_the_webcam():
    source = FakeSource(solid(200))
    pump = FramePump(source, FakeFace(), FakeVcam())
    pump.set_covered(True)
    for _ in range(FADE_FRAMES):
        pump.step()
    pump.set_covered(False)
    levels = [int(pump.step()[0, 0, 0]) for _ in range(FADE_FRAMES)]
    assert levels[-1] == 200 and levels[0] < 200
    assert pump.step() is source.frame


def test_the_face_comes_in_from_its_breathing_low_point():
    now = [100.0]
    face = FakeFace()
    pump = FramePump(FakeSource(), face, FakeVcam(), clock=lambda: now[0])
    now[0] = 250.0
    pump.set_covered(True)
    pump.step()
    assert face.times == [0.0]


def test_no_webcam_picture_holds_the_face_instead_of_a_frozen_or_black_frame():
    source = FakeSource()
    source.frame = None
    pump = FramePump(source, FakeFace(), FakeVcam(), fade_frames=1)
    assert int(pump.step()[0, 0, 0]) == 0  # the face, even though live


def test_the_pump_thread_sends_frames_and_close_releases_both_devices():
    source, vcam = FakeSource(), FakeVcam()
    pump = FramePump(source, FakeFace(), vcam)
    pump.start()
    try:
        for _ in range(200):
            if len(vcam.sent) >= 3:
                break
            import time

            time.sleep(0.01)
        assert len(vcam.sent) >= 3 and pump.running
    finally:
        pump.close()
    assert vcam.closed and source.closed and not pump.running


def test_a_driver_failure_stops_the_feed_without_raising():
    vcam = FakeVcam(fail_after=2)
    pump = FramePump(FakeSource(), FakeFace(), vcam)
    pump.start()
    pump._thread.join(2)
    assert pump.failed and not pump.running
    pump.close()


def test_close_releases_the_webcam_even_when_the_virtual_camera_fails_to_close():
    source = FakeSource()
    pump = FramePump(source, FakeFace(), FakeVcam(close_error=OSError("gone")))
    pump.close()
    assert source.closed


# -- the webcam stream


class FakePipe:
    def __init__(self):
        self.chunks = queue.Queue()

    def read(self, n):
        return self.chunks.get(timeout=5)

    def close(self):
        self.chunks.put(b"")


class FakeProc:
    def __init__(self, frames=(), eof=False):
        self.stdout = FakePipe()
        for frame in frames:
            self.stdout.chunks.put(frame)
        if eof:
            self.stdout.chunks.put(b"")
        self.killed = False

    def kill(self):
        self.killed = True
        self.stdout.chunks.put(b"")

    def wait(self, timeout=None):
        return 0


FRAME = bytes(WIDTH * HEIGHT * 3)


def stream_with(*procs, ffmpeg="ffmpeg.exe", device="Integrated Camera"):
    started, calls = list(procs), []

    def popen(args):
        calls.append(args)
        return started.pop(0)

    def find(exe, index):
        if isinstance(device, Exception):
            raise device
        return device

    return FfmpegStream(0, popen=popen, ffmpeg=lambda: ffmpeg, find_device=find, start_timeout=0.5), calls


def test_the_stream_keeps_the_newest_frame_and_close_kills_ffmpeg():
    proc = FakeProc([FRAME])
    stream, calls = stream_with(proc)
    stream.open()
    frame = stream.latest()
    assert frame.shape == (HEIGHT, WIDTH, 3) and frame.dtype == np.uint8
    assert len(calls) == 1 and "-video_size" in calls[0]
    stream.close()
    assert proc.killed and stream.latest() is None and not stream.alive


def test_a_camera_that_cant_do_720p_is_opened_at_its_own_size():
    first, second = FakeProc(eof=True), FakeProc([FRAME])
    stream, calls = stream_with(first, second)
    stream.open()
    assert len(calls) == 2 and "-video_size" not in calls[1]
    assert first.killed  # the failed try leaves nothing running
    stream.close()


def test_an_unplugged_webcam_gives_no_picture_rather_than_a_frozen_one():
    proc = FakeProc([FRAME])
    stream, _ = stream_with(proc)
    stream.open()
    proc.stdout.chunks.put(b"")  # ffmpeg ends: unplugged, or another app took the camera
    stream._thread.join(2)
    assert stream.latest() is None and not stream.alive
    stream.close()


@pytest.mark.parametrize("ffmpeg,device", [(None, "cam"), ("ffmpeg.exe", CameraError("no camera"))])
def test_no_ffmpeg_or_no_camera_is_webcam_missing(ffmpeg, device):
    stream, calls = stream_with(ffmpeg=ffmpeg, device=device)
    with pytest.raises(WebcamMissing):
        stream.open()
    assert calls == []


def test_a_webcam_that_never_sends_a_picture_is_webcam_missing_and_released():
    procs = [FakeProc(), FakeProc()]
    stream, calls = stream_with(*procs)
    with pytest.raises(WebcamMissing):
        stream.open()
    assert len(calls) == 2 and all(p.killed for p in procs)


def test_ffmpeg_gets_an_argument_list_with_the_device_as_one_item():
    args = ffmpeg_args("ffmpeg.exe", 'Cam "A" & calc', ())
    assert args[args.index("-i") + 1] == 'video=Cam "A" & calc'
    assert args[-1] == "pipe:1" and "rawvideo" in args


def test_the_camera_tool_uses_meetingports_frame_instead_of_opening_the_webcam_again(monkeypatch):
    def no_subprocess(*args, **kwargs):
        raise AssertionError("the webcam must not be opened a second time")

    monkeypatch.setattr(subprocess, "run", no_subprocess)
    webcam_mod.share(FakeSource(solid(120, 1280, 720)))
    try:
        data = FfmpegCamera(0).grab()
    finally:
        webcam_mod.share(None)
    assert data[:2] == b"\xff\xd8"  # a JPEG, in memory
    assert webcam_mod.shared_frame() is None


# -- the mic guard


class FakeMixer:
    def __init__(self, sessions=None, devices=None, fail_apps=False, fail_set=False):
        self.sessions = dict(sessions or {})
        self.devices = dict(devices or {})
        self.fail_apps = fail_apps
        self.fail_set = fail_set
        self.calls = []

    def app_sessions(self, apps):
        if self.fail_apps:
            raise OSError("COM error")
        return [(k, m) for k, m in self.sessions.items() if k.split(":")[0] in apps]

    def set_app_mute(self, key, muted):
        if self.fail_set:
            raise OSError("COM error")
        self.calls.append((key, muted))
        self.sessions[key] = muted

    def endpoints(self):
        return list(self.devices.items())

    def set_endpoint_mute(self, device, muted):
        if self.fail_set:
            raise OSError("COM error")
        self.calls.append((device, muted))
        self.devices[device] = muted


def test_app_mode_mutes_only_the_browser_and_puts_back_only_what_it_muted(tmp_path):
    mixer = FakeMixer({"chrome.exe:10": False, "chrome.exe:10#2": True, "zoom.exe:5": False}, {"mic": False})
    guard = MicGuard(mixer, saved_path=tmp_path / "meetingport.json")
    assert guard.cover() == MuteResult("app", False)
    assert mixer.sessions == {"chrome.exe:10": True, "chrome.exe:10#2": True, "zoom.exe:5": False}
    assert mixer.devices == {"mic": False}  # ARVEX still hears him
    assert guard.restore() is True
    assert mixer.sessions == {"chrome.exe:10": False, "chrome.exe:10#2": True, "zoom.exe:5": False}


def test_a_mic_that_was_already_muted_stays_muted(tmp_path):
    mixer = FakeMixer({"chrome.exe:10": True})
    guard = MicGuard(mixer, saved_path=tmp_path / "m.json")
    assert guard.cover() == MuteResult("app", True)
    guard.restore()
    assert mixer.sessions == {"chrome.exe:10": True} and mixer.calls == []


def test_covering_twice_keeps_what_the_first_cover_saved():
    mixer = FakeMixer({"chrome.exe:10": False})
    guard = MicGuard(mixer)
    guard.cover()
    assert guard.cover() == MuteResult("app", False)  # not "was muted": it was ARVEX that muted it
    guard.restore()
    assert mixer.sessions == {"chrome.exe:10": False}


def test_a_browser_mic_opened_while_covered_is_muted_too_and_unmuted_after():
    mixer = FakeMixer({})
    guard = MicGuard(mixer)
    assert guard.cover().how == "app"  # Meet hasn't opened the mic yet: nothing to mute, nothing heard
    mixer.sessions["msedge.exe:7"] = False
    assert guard.sweep() == 1
    assert mixer.sessions["msedge.exe:7"] is True
    guard.restore()
    assert mixer.sessions["msedge.exe:7"] is False


def test_sweep_does_nothing_when_not_covering():
    mixer = FakeMixer({"chrome.exe:1": False})
    assert MicGuard(mixer).sweep() == 0
    assert mixer.sessions["chrome.exe:1"] is False


def test_sweep_leaves_a_session_he_muted_himself_before_cover():
    mixer = FakeMixer({"chrome.exe:1": True})
    guard = MicGuard(mixer)
    guard.cover()
    mixer.sessions["chrome.exe:1"] = True
    assert guard.sweep() == 0
    guard.restore()
    assert mixer.sessions["chrome.exe:1"] is True


def test_when_the_browsers_mic_cant_be_read_the_mic_device_is_muted_and_said(tmp_path):
    mixer = FakeMixer(devices={"mic-a": False, "mic-b": True}, fail_apps=True)
    guard = MicGuard(mixer)
    assert guard.cover() == MuteResult("endpoint", False)
    assert mixer.devices == {"mic-a": True, "mic-b": True}
    guard.restore()
    assert mixer.devices == {"mic-a": False, "mic-b": True}  # the one he had muted stays muted


def test_endpoint_mode_can_be_chosen():
    mixer = FakeMixer({"chrome.exe:1": False}, {"mic": False})
    assert MicGuard(mixer, mode="endpoint").cover().how == "endpoint"
    assert mixer.sessions["chrome.exe:1"] is False


def test_a_failed_mute_never_looks_like_a_working_one():
    mixer = FakeMixer({"chrome.exe:1": False}, fail_set=True)
    assert MicGuard(mixer).cover().how == "none"
    assert MicGuard(NoMixer()).cover().how == "none"
    assert MicGuard(FakeMixer({"chrome.exe:1": False}), mode="off").cover().how == "none"


def test_what_to_unmute_is_saved_before_muting_and_recovered_after_a_crash(tmp_path):
    saved = tmp_path / "meetingport.json"
    mixer = FakeMixer({"chrome.exe:10": False}, {"mic": False})
    seen_in_file = []
    original = mixer.set_app_mute

    def spy(key, muted):
        seen_in_file.append(json.loads(saved.read_text(encoding="utf-8")))
        original(key, muted)

    mixer.set_app_mute = spy
    MicGuard(mixer, saved_path=saved).cover()  # ARVEX "crashes" here: no restore
    assert seen_in_file[0]["apps"] == ["chrome.exe:10"]
    assert mixer.sessions["chrome.exe:10"] is True

    after = MicGuard(mixer, saved_path=saved)
    assert after.recover() is True
    assert mixer.sessions["chrome.exe:10"] is False
    assert json.loads(saved.read_text(encoding="utf-8")) == {"apps": [], "endpoints": []}


def test_a_failed_put_back_stays_saved_for_the_next_start(tmp_path):
    saved = tmp_path / "meetingport.json"
    mixer = FakeMixer(devices={"mic": False}, fail_apps=True)
    guard = MicGuard(mixer, saved_path=saved)
    guard.cover()
    mixer.fail_set = True
    assert guard.restore() is False
    assert json.loads(saved.read_text(encoding="utf-8"))["endpoints"] == ["mic"]
    mixer.fail_set = False
    assert MicGuard(mixer, saved_path=saved).recover() is True
    assert mixer.devices == {"mic": False}


def test_a_broken_saved_file_is_ignored(tmp_path):
    saved = tmp_path / "meetingport.json"
    saved.write_text("{not json", encoding="utf-8")
    assert MicGuard(FakeMixer(), saved_path=saved).recover() is True


def test_restore_is_safe_to_call_twice_and_without_a_cover():
    mixer = FakeMixer({"chrome.exe:1": False})
    guard = MicGuard(mixer)
    assert guard.restore() is True
    guard.cover()
    assert guard.restore() is True and guard.restore() is True
    assert mixer.calls == [("chrome.exe:1", True), ("chrome.exe:1", False)]

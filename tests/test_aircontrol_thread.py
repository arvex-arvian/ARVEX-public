"""Air Control worker (#1209) on its real thread with fakes: start, every stop path, crashes, the real opener
without mediapipe, and the winput mouse helpers. No webcam, mediapipe or mouse."""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from arvex import winput
from arvex.aircontrol import AirControl, AirSetupError, open_real

from .air_control_fakes import DESK, Clock, FakeCamera, FakeCursor, FakeHands, build, wait_for
from .test_airgestures import hand


def test_start_arm_and_stop_release_everything_and_report_off():
    worker, camera, hands, mouse, changes, cursor = build(hands=FakeHands([hand()]))
    worker.start()
    assert changes[0] == ("warming", "")
    assert wait_for(lambda: cursor.started == 1)
    assert mouse.moves == []  # not armed yet
    worker.arm()
    assert wait_for(lambda: mouse.moves)
    worker.stop("voice")
    assert not worker.running
    assert camera.released == 1 and hands.closed == 1
    assert cursor.stopped == 1 and cursor.states[-1] is None  # the glowing cursor is gone too
    assert changes[-1] == ("off", "voice") and worker.mode == "off"
    worker.stop("voice")  # twice is fine
    assert camera.released == 1


@pytest.mark.parametrize("reason", ["camera", "kill"])
def test_a_stop_reason_from_the_skill_ends_the_session_within_a_second(reason):
    flag = {"stop": None}
    worker, camera, hands, mouse, changes, cursor = build(should_run=lambda: flag["stop"])
    worker.start()
    worker.arm()
    flag["stop"] = reason
    assert wait_for(lambda: not worker.running, 1.0)
    assert changes[-1] == ("off", reason) and camera.released == 1 and cursor.stopped == 1


def test_a_locked_screen_stops_it():
    state = {"locked": False}
    worker, camera, hands, mouse, changes, cursor = build(locked=lambda: state["locked"])
    worker.start()
    state["locked"] = True
    assert wait_for(lambda: not worker.running, 1.0)
    assert changes[-1] == ("off", "locked") and camera.released == 1


def test_a_crash_in_the_hand_model_still_releases_the_camera():
    class Boom(FakeHands):
        def detect(self, frame, timestamp_ms):
            raise ValueError("bad frame")

    worker, camera, hands, mouse, changes, cursor = build(hands=Boom())
    worker.start()
    assert wait_for(lambda: not worker.running, 1.0)
    assert changes[-1] == ("off", "error") and camera.released == 1 and hands.closed == 1 and cursor.stopped == 1


def test_a_camera_that_stops_giving_frames_ends_the_session():
    clock = Clock()

    class Dead(FakeCamera):
        def read(self):
            clock.t += 1.0
            return False, None

    worker, camera, hands, mouse, changes, cursor = build(camera=Dead(ok=False), clock=clock)
    worker.start()
    assert wait_for(lambda: not worker.running, 1.0)
    assert changes[-1] == ("off", "camera lost")


def test_a_failing_stop_check_ends_the_session_instead_of_running_on():
    def boom():
        raise RuntimeError("x")

    worker, camera, hands, mouse, changes, cursor = build(should_run=boom)
    worker.start()
    assert wait_for(lambda: not worker.running, 1.0)
    assert changes[-1] == ("off", "error")


def test_a_failing_callback_or_cursor_does_not_kill_the_worker():
    class BadCursor(FakeCursor):
        def start(self):
            raise OSError("no window")

        def stop(self):
            raise OSError("gone")

    worker = AirControl(0, Path("m"), DESK, lambda: None, lambda m, r: (_ for _ in ()).throw(RuntimeError("x")),
                        opener=lambda i, p: (FakeCamera(), FakeHands()), mouse=object(), cursor=BadCursor(),
                        locked=lambda: False)
    worker.start()
    assert worker.running
    worker.stop("voice")
    assert not worker.running and worker.mode == "off"


def test_a_setup_error_means_no_thread_and_no_camera():
    def opener(i, p):
        raise AirSetupError("camera")

    worker = AirControl(0, Path("m"), DESK, lambda: None, lambda m, r: None, opener=opener, cursor=FakeCursor())
    with pytest.raises(AirSetupError):
        worker.start()
    assert not worker.running and worker.mode == "off"


def test_start_twice_is_refused():
    worker, *_ = build()
    worker.start()
    try:
        with pytest.raises(RuntimeError):
            worker.start()
    finally:
        worker.stop("voice")


def test_missing_mediapipe_is_a_deps_error_not_a_crash(monkeypatch, tmp_path):
    for name in ("cv2", "mediapipe"):
        monkeypatch.setitem(sys.modules, name, None)  # makes `import` raise ImportError
    model = tmp_path / "m.task"
    model.write_bytes(b"x")
    with pytest.raises(AirSetupError) as caught:
        open_real(0, model)
    assert caught.value.kind == "deps"


def test_a_missing_model_file_is_a_model_error_before_the_camera_opens(monkeypatch, tmp_path):
    class Cv2:
        def VideoCapture(self, *a):
            raise AssertionError("the camera must not open without the model")

    fake_mp = type(sys)("mediapipe")
    tasks = type(sys)("mediapipe.tasks")
    tasks.python = type(sys)("mediapipe.tasks.python")
    tasks.python.vision = object()
    for name, module in (("cv2", Cv2()), ("mediapipe", fake_mp), ("mediapipe.tasks", tasks),
                         ("mediapipe.tasks.python", tasks.python), ("mediapipe.tasks.python.vision", object())):
        monkeypatch.setitem(sys.modules, name, module)
    with pytest.raises(AirSetupError) as caught:
        open_real(0, tmp_path / "missing.task")
    assert caught.value.kind == "model"


def test_a_model_that_fails_to_load_after_the_camera_opened_releases_the_camera(monkeypatch, tmp_path):
    class Cap:
        def __init__(self):
            self.released = 0

        def isOpened(self):
            return True

        def set(self, *a):
            return True

        def release(self):
            self.released += 1

    def refuse(options):
        raise RuntimeError("Unable to open file at hand_landmarker.task")  # MediaPipe's own error for a bad .task

    cap = Cap()
    cv2 = SimpleNamespace(VideoCapture=lambda *a: cap, CAP_DSHOW=700, CAP_PROP_FRAME_WIDTH=3,
                          CAP_PROP_FRAME_HEIGHT=4, CAP_PROP_FPS=5)
    vision = SimpleNamespace(HandLandmarkerOptions=lambda **kw: kw, RunningMode=SimpleNamespace(VIDEO="video"),
                             HandLandmarker=SimpleNamespace(create_from_options=refuse))
    python = SimpleNamespace(BaseOptions=lambda **kw: kw, vision=vision)
    tasks = SimpleNamespace(python=python)
    for name, module in (("cv2", cv2), ("mediapipe", SimpleNamespace(tasks=tasks)), ("mediapipe.tasks", tasks),
                         ("mediapipe.tasks.python", python), ("mediapipe.tasks.python.vision", vision)):
        monkeypatch.setitem(sys.modules, name, module)
    model = tmp_path / "hand_landmarker.task"
    model.write_bytes(b"not a model")
    with pytest.raises(AirSetupError) as caught:
        open_real(0, model)
    assert caught.value.kind == "model" and cap.released == 1


def test_click_is_one_down_and_one_up_of_the_same_button():
    assert winput.click_flags() == (winput.MOUSEEVENTF_LEFTDOWN, winput.MOUSEEVENTF_LEFTUP)
    assert winput.click_flags(right=True) == (winput.MOUSEEVENTF_RIGHTDOWN, winput.MOUSEEVENTF_RIGHTUP)


def test_mouse_functions_report_false_off_windows(monkeypatch):
    monkeypatch.setattr(winput.sys, "platform", "linux")
    assert winput.move_mouse(10, 10) is False
    assert winput.click() is False

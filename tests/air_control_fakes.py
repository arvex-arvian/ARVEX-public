"""Fakes for the Air Control tests (#1209): camera, hand model, mouse, glowing cursor, skill worker, hub, assistant.
No webcam, mediapipe, mouse, window or microphone."""

import asyncio
import time
from pathlib import Path

from arvex.aircontrol import AirControl
from arvex.airgestures import Rect
from arvex.pause import ToolPause

DESK = Rect(0, 0, 1920, 1080)


class FakeCamera:
    def __init__(self, ok=True):
        self.ok, self.released = ok, 0

    def read(self):
        time.sleep(0.001)
        return (self.ok, object() if self.ok else None)

    def release(self):
        self.released += 1


class FakeHands:
    def __init__(self, script=None):
        self.script, self.closed, self.calls = script or [], 0, 0

    def detect(self, frame, timestamp_ms):
        self.calls += 1
        return self.script[min(self.calls - 1, len(self.script) - 1)] if self.script else None

    def close(self):
        self.closed += 1


class FakeMouse:
    def __init__(self, move_ok=True, click_ok=True):
        self.moves, self.clicks, self.move_ok, self.click_ok = [], [], move_ok, click_ok

    def move_mouse(self, x, y):
        self.moves.append((x, y))
        return self.move_ok

    def click(self, right=False):
        self.clicks.append("right" if right else "left")
        return self.click_ok


class FakeCursor:
    """Stands in for AirCursor (#1211): records what it was told."""

    def __init__(self):
        self.states, self.started, self.stopped = [], 0, 0

    def start(self):
        self.started += 1
        return True

    def update(self, state):
        self.states.append(state)

    def stop(self):
        self.stopped += 1


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def build(camera=None, hands=None, mouse=None, should_run=lambda: None, locked=lambda: False, clock=None):
    camera, hands, mouse, cursor = camera or FakeCamera(), hands or FakeHands(), mouse or FakeMouse(), FakeCursor()
    changes = []
    worker = AirControl(0, Path("model.task"), DESK, should_run, lambda m, r: changes.append((m, r)),
                        opener=lambda i, p: (camera, hands), mouse=mouse, cursor=cursor, locked=locked,
                        clock=clock or time.monotonic)
    return worker, camera, hands, mouse, changes, cursor


def stepper(**kwargs):
    """A worker armed but not threaded: `_step` is driven by hand, with a fake clock."""
    clock = Clock()
    worker, camera, hands, mouse, changes, cursor = build(clock=clock, **kwargs)
    worker._set_mode("warming")
    worker.arm()
    return worker, mouse, changes, clock, cursor


def wait_for(cond, seconds=2.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.005)
    return False


# ---- the skill's side ----------------------------------------------------------------------------
class FakeWorker:
    instances: list = []

    def __init__(self, index, model, desktop, should_run, on_change, fail=None):
        self.index, self.should_run, self.on_change, self.fail = index, should_run, on_change, fail
        self.mode, self.running, self.armed, self.paused, self.stops = "off", False, False, False, []
        FakeWorker.instances.append(self)

    def start(self):
        if self.fail:
            raise self.fail
        self.running, self.mode = True, "warming"
        self.on_change("warming", "")

    def arm(self):
        self.armed, self.mode = True, "active"
        self.on_change("active", "")

    def set_paused(self, paused):
        self.paused, self.mode = paused, "paused" if paused else "active"

    def stop(self, reason, timeout=1.0):
        self.stops.append(reason)
        if self.running:
            self.running, self.mode = False, "off"
            self.on_change("off", reason)


class FakeHub:
    def __init__(self):
        self.state, self.air, self.sent = "idle", None, []

    async def broadcast(self, message):
        self.sent.append(message)


class FakeAssistant:
    def __init__(self, skills):
        self.skills, self.pause, self.said = skills, ToolPause(), []

    async def say(self, line):
        self.said.append(line)
        return True


async def settle(times=5):
    for _ in range(times):
        await asyncio.sleep(0.02)


async def wait_until(cond, seconds=2.0):
    end = asyncio.get_running_loop().time() + seconds
    while asyncio.get_running_loop().time() < end:
        if cond():
            return True
        await asyncio.sleep(0.01)
    return False

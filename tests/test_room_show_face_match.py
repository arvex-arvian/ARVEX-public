"""#2213: the face window's sand forms only where the overlay forms the face, a stop never waits on a slow monitor
read, and the sand child's watchdog ends in the right order. Fakes only, no windows and no real child."""

import asyncio
import contextlib
import threading
import time
from types import SimpleNamespace

import pytest

from arvex.skills import SkillContext, _sand_main, _show_screens
from arvex.skills.room_show import RoomShowSkill

from .test_room_show_screens import Hub, face_screens
from .test_sand_route import DILSHAN, PRIVATE
from .test_show_screens import screens

TOP = (1907, -1707, 3440, 1440)  # the face monitor in face_screens()
LAP = (0, 0, 1920, 1080)  # PRIVATE's laptop screen


@pytest.fixture(autouse=True)
def _tkinter_found(monkeypatch):
    monkeypatch.setattr(_show_screens, "_has_tkinter", lambda: True)


async def test_a_play_records_where_the_overlay_forms_the_face():
    sand, _ = screens()
    assert sand.face_rect is None  # not known before the first play
    await sand.play("wake", 500, True)
    assert sand.face_rect == TOP
    lap, _ = screens(PRIVATE, host="private")
    await lap.play("wake", 500, True)
    assert lap.face_rect == LAP  # PRIVATE's solo face
    await lap.play("wake", 500, False)
    assert lap.face_rect == _show_screens.NO_FACE  # joined: the face forms on TOP, on the other laptop
    await sand.stop()
    await lap.stop()


async def test_a_play_that_finds_no_route_screen_forgets_the_last_face():
    sand, _ = screens()
    await sand.play("wake", 500, True)
    sand._monitors = list
    assert await sand.play("wake", 500, True) == 0.0 and sand.face_rect is None


def cue_skill(overlay):
    hub, (plan, _) = Hub(), face_screens()
    skill = RoomShowSkill()
    skill._ctx = SkillContext(hub=hub, assistant=SimpleNamespace(screens=plan))
    skill.show = SimpleNamespace(screens=SimpleNamespace(local=SimpleNamespace(face_rect=overlay)),
                                 stop=lambda: asyncio.sleep(0), dark=None)
    return skill, hub


@pytest.mark.parametrize("overlay", [TOP, None])  # the same screen, or not known (no play yet): as before
async def test_the_face_window_gets_its_sand_when_the_overlay_forms_the_face_on_its_screen(overlay):
    skill, hub = cue_skill(overlay)
    await skill._cue(7.2)
    assert hub.sent[0]["type"] == "sand" and hub.sent[0]["rect"] == list(TOP)


@pytest.mark.parametrize("overlay", [LAP, _show_screens.NO_FACE])
async def test_a_face_formed_elsewhere_gets_a_bare_sand_when_the_sand_arrives_not_before(overlay):
    skill, hub = cue_skill(overlay)
    started = time.monotonic()
    await skill._cue(0.3)
    assert hub.sent == []  # no sand into the face window, and it doesn't form yet
    await asyncio.wait_for(wait_until(lambda: hub.sent), 2)
    assert hub.sent == [{"type": "sand"}] and time.monotonic() - started >= 0.25


async def test_a_newer_cue_or_close_drops_the_waiting_bare_sand():
    skill, hub = cue_skill(LAP)
    await skill._cue(0.2)
    await skill._cue(0.0)  # the show was stopped: form now
    await skill._cue(0.2)
    await skill.close()
    await asyncio.sleep(0.4)
    assert hub.sent == [{"type": "sand"}]


async def wait_until(check):
    while not check():
        await asyncio.sleep(0.01)


async def test_a_stop_during_a_slow_monitor_read_returns_at_once_and_starts_no_child():
    reading, gate = threading.Event(), threading.Event()

    def slow_monitors():
        reading.set()
        gate.wait(2)
        return DILSHAN

    sand, spawn = screens()
    sand._monitors = slow_monitors
    playing = asyncio.create_task(sand.play("wake", 500, True))
    assert await asyncio.to_thread(reading.wait, 2)
    started = time.perf_counter()
    await sand.stop()
    assert time.perf_counter() - started < 0.5
    gate.set()
    assert await asyncio.wait_for(playing, 3) == 0.0
    assert spawn.argvs == [] and not sand.busy()


class Done(Exception):
    pass


def watch(monkeypatch, *, stdin_closed, ends_on_quit):
    said, exits = [], []
    monkeypatch.setattr(_sand_main, "_wait_for_eof", lambda closed: closed.set() if stdin_closed else None)
    monkeypatch.setattr(_sand_main, "say", said.append)
    monkeypatch.setattr(_sand_main.time, "sleep", lambda s: None)

    def exit_(code):
        exits.append(code)
        raise Done

    monkeypatch.setattr(_sand_main.os, "_exit", exit_)
    player = SimpleNamespace(reason="", quit_reason="", total=10.0, last_tick=0.0, clock=lambda: 1.0,
                             perf=lambda: 5.0 if not stdin_closed else 0.1, summary=lambda: "frames=3")
    if ends_on_quit:  # the frame loop sees quit_reason on its next tick and ends cleanly
        monkeypatch.setattr(_sand_main.time, "sleep", lambda s: setattr(player, "reason", player.quit_reason))
    with contextlib.nullcontext() if ends_on_quit else pytest.raises(Done):
        _sand_main._watchdog(player)
    return player, said, exits


def test_a_stop_asks_the_frame_loop_first_and_it_ends_cleanly(monkeypatch):
    player, said, exits = watch(monkeypatch, stdin_closed=True, ends_on_quit=True)
    assert player.quit_reason == "stopped" and said == [] and exits == []  # one "done" line, the loop's own


def test_a_stop_with_a_frozen_loop_still_ends_the_process(monkeypatch):
    player, said, exits = watch(monkeypatch, stdin_closed=True, ends_on_quit=False)
    assert player.quit_reason == "stopped" and said == ["done stopped frames=3"] and exits == [0]


def test_a_frozen_loop_without_a_stop_ends_as_frozen(monkeypatch):
    player, said, exits = watch(monkeypatch, stdin_closed=False, ends_on_quit=False)
    assert player.quit_reason == "" and said == ["done frozen frames=3"] and exits == [0]

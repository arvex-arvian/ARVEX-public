"""Starting the face watcher and moving the face windows (#1996): which laptop asks and how, the solo face opened and
closed again on this PC's screens, and `ARVEX_SHOW_PEER_WAIT`. Fake screens and windows; the watcher is replaced,
so no socket or real wait."""

import asyncio
import logging
import threading
import time
from types import SimpleNamespace

import pytest

from arvex.screens import Screens, plan_screens
from arvex.startup import face_wait_start
from arvex.startup.face_route import NO_FACE
from arvex.startup.face_wait import OWNER, PEER_WAIT, WAITING
from arvex.startup.face_wait_start import peer_wait, place_face, start_face_wait
from arvex.startup.faces import close_screens_when_face_closes

from .show_link_helpers import FOLLOWER_IP, LEADER_IP
from .test_face_route import PRIVATE

LINK = {"ARVEX_SHOW_BIND": FOLLOWER_IP, "ARVEX_SHOW_PEER": LEADER_IP, "ARVEX_SHOW_KEY": "q" * 40}


def assistant(route_face, calls=None, fail=False):
    screens = Screens("http://127.0.0.1:8765", plan_screens(PRIVATE, route_face), lambda *_: None)
    screens.solo_face, screens.route_face = "1", route_face
    if calls is None:
        return SimpleNamespace(screens=screens)

    def close():
        calls.append("close")
        if fail:
            raise OSError("no browser")

    def reopen(wait_sand=None):  # a reopen that waits for sand stays black: no wake show sends it now (#2010)
        calls.append("open" if wait_sand is False else "open, black until sand")

    return SimpleNamespace(screens=screens, close_windows=close, open_windows=reopen)


async def test_the_solo_face_opens_on_its_screen_and_closes_back_to_background_screens():
    calls = []
    a = assistant(NO_FACE, calls)
    assert await place_face(a, True, pause=0)
    assert a.screens.plan.face.number == 1 and a.screens.route_face == "1" and calls == ["close", "open"]
    assert await place_face(a, False, pause=0)
    assert a.screens.plan.face is None and a.screens.route_face == NO_FACE
    assert sorted(m.number for m in a.screens.plan.black) == [1, 2] and calls == ["close", "open"] * 2


async def test_a_window_that_won_t_move_is_logged_not_raised(caplog):
    caplog.set_level(logging.INFO, "arvex")
    assert not await place_face(assistant(NO_FACE, [], fail=True), True, pause=0)
    assert "couldn't open the face window (OSError)" in caplog.text


async def test_without_face_windows_only_the_plan_changes():
    a = assistant(NO_FACE)
    assert await place_face(a, True, pause=0) and a.screens.plan.face.number == 1


def test_the_face_is_planned_under_the_screens_lock():
    """A spoken "move to screen 2" holds the same lock, so the two plans can't overwrite each other halfway."""
    screens = assistant(NO_FACE).screens
    done = threading.Event()
    with screens._lock:
        mover = threading.Thread(target=lambda: (screens.place_route_face("1"), done.set()))
        mover.start()
        assert not done.wait(0.2) and screens.plan.face is None
    mover.join(2)
    assert screens.plan.face.number == 1 and screens.route_face == "1"


@pytest.fixture
def watched(monkeypatch):
    started = []

    async def fake_watch(wait, ask, place, heartbeat):
        started.append((ask, heartbeat))

    monkeypatch.setattr(face_wait_start, "watch", fake_watch)
    return started


@pytest.mark.parametrize("role,route_face,state,heartbeat", [("leader", NO_FACE, WAITING, True),
                                                              ("leader", "2", OWNER, True)])
async def test_the_watcher_runs_where_it_is_needed(watched, role, route_face, state, heartbeat):
    a = assistant(route_face)
    a.skills = []
    task = await start_face_wait(a, {**LINK, "ARVEX_SHOW_ROLE": role})
    await asyncio.wait_for(task, 1)
    assert a.face_wait.state == state and a.face_wait.owner == "DILSHAN" and watched[0][1] == heartbeat


async def test_the_follower_with_the_face_has_nothing_to_ask(watched):
    a = assistant("2")
    assert await start_face_wait(a, {**LINK, "ARVEX_SHOW_ROLE": "follower"}) is None
    assert a.face_wait.state == OWNER and watched == []


@pytest.mark.parametrize("route_face,role", [("", "follower"), (NO_FACE, "")])
async def test_with_the_show_off_or_solo_nothing_starts(watched, route_face, role):
    a = assistant(route_face)
    assert await start_face_wait(a, {**LINK, "ARVEX_SHOW_ROLE": role}) is None
    assert not hasattr(a, "face_wait") and watched == []


async def test_a_leader_whose_route_face_isn_t_plugged_in_still_pings(watched):
    a = assistant("")  # the face opened on ARVEX_FACE_SCREEN; the follower must still hear this ARVEX
    await asyncio.wait_for(await start_face_wait(a, {**LINK, "ARVEX_SHOW_ROLE": "leader"}), 1)
    assert watched[0][1] and not hasattr(a, "face_wait")


async def test_a_follower_that_can_t_hear_the_leader_opens_no_solo_face(watched, caplog):
    caplog.set_level(logging.INFO, "arvex")
    a = assistant(NO_FACE)
    a.skills = []  # no room show here: it can't draw the sand, so it doesn't follow
    assert await start_face_wait(a, {**LINK, "ARVEX_SHOW_ROLE": "follower"}) is None
    assert watched == [] and a.face_wait.state == WAITING and "can't hear DILSHAN's ARVEX" in caplog.text


async def test_the_waiting_follower_counts_the_leaders_packets(watched):
    a = assistant(NO_FACE)
    follower = SimpleNamespace(heard_ms=None)
    a.skills = [SimpleNamespace(name="room_show", role=SimpleNamespace(follower=follower))]
    await asyncio.wait_for(await start_face_wait(a, {**LINK, "ARVEX_SHOW_ROLE": "follower"}), 1)
    ask = watched[0][0]
    assert not await ask()
    follower.heard_ms = round(time.time() * 1000)  # the leader's ping just came
    assert await ask()


class _Done(Exception):
    pass


class SoloFaceScreens:
    """Side screens open; the solo face was open for the first look, then the watcher closed it (`after`). Every
    look reads `route_face`, so the loop ends after 20 of them with no real wait."""

    def __init__(self, after):
        self.windows, self.closed, self.looks, self.hub_looks, self._after = [object()], [], 0, 0, after

    @property
    def route_face(self):
        self.looks += 1
        if self.looks > 20:
            raise _Done
        return "1" if self.looks == 1 else self._after

    def close(self):
        self.closed.append(1)


@pytest.mark.parametrize("after,closes", [(NO_FACE, False), ("1", True)])
async def test_closing_the_solo_face_keeps_the_background_screens(after, closes):
    screens = SoloFaceScreens(after)
    hub = SimpleNamespace(has_clients=False)
    first = SimpleNamespace(has_clients=True)
    with pytest.raises(_Done):
        await close_screens_when_face_closes(_Looks(screens, first, hub), screens, grace=0, poll=0)
    assert bool(screens.closed) == closes  # a face closed by hand ("1" stays) still takes the side screens with it


class _Looks:
    """The face page is connected on the first look only."""

    def __init__(self, screens, first, later):
        self._screens, self._first, self._later = screens, first, later

    @property
    def has_clients(self):
        self._screens.hub_looks += 1
        if self._screens.hub_looks > 20:  # the loop ends even if it never reads route_face
            raise _Done
        return (self._first if self._screens.hub_looks == 1 else self._later).has_clients


@pytest.mark.parametrize("raw,want", [("", PEER_WAIT), ("5", 5.0), ("-3", 0.0), ("soon", PEER_WAIT)])
def test_the_wait_setting(raw, want):
    assert peer_wait({"ARVEX_SHOW_PEER_WAIT": raw}) == want

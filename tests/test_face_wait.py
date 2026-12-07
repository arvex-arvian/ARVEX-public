"""One face only, whichever laptop starts first (#1996): the laptop without the route's face waits for the other's
ARVEX, opens a solo face only after `ARVEX_SHOW_PEER_WAIT`, and closes it when the other answers later. A fake peer
and a fake clock: no socket, no window, no real sleep."""

import logging

import pytest

from arvex.startup.face_wait import HERE, OWNER, PEER, SOLO, WAITING, FaceWait, settle_face, watch


class Room:
    """The fake clock, the other laptop's ARVEX (up from `peer_at` s until `peer_gone` s; None: never), and the
    face windows this PC opened (True) or closed (False)."""

    def __init__(self, peer_at=None, peer_gone=None, horizon=300.0, place_ok=True):
        self.now, self.peer_at, self.peer_gone, self.horizon, self.place_ok = 0.0, peer_at, peer_gone, horizon, place_ok
        self.placed, self.asks = [], 0

    def clock(self):
        return self.now

    async def sleep(self, seconds):
        self.now += seconds
        if self.now > self.horizon:
            raise _Horizon

    async def ask(self):
        self.asks += 1
        up = self.peer_at is not None and self.now >= self.peer_at
        return up and (self.peer_gone is None or self.now < self.peer_gone)

    async def place(self, face):
        self.placed.append((self.now, face))
        return self.place_ok

    async def run(self, wait, heartbeat=False):
        try:
            await watch(wait, self.ask, self.place, heartbeat, step=5.0, sleep=self.sleep)
        except _Horizon:
            pass


class _Horizon(Exception):
    pass


def waiting(room, wait=60.0):
    return FaceWait("dilshan", False, wait, room.clock)


async def test_started_first_it_opens_no_face_and_the_late_leader_keeps_it_that_way():
    room = Room(peer_at=20.0)  # the other laptop's ARVEX comes up 20 s later
    wait = waiting(room)
    await room.run(wait)
    assert room.placed == [] and wait.state == PEER and room.now < 30  # stopped asking once it answered


async def test_started_second_the_leader_answers_at_once_and_no_face_opens():
    room = Room(peer_at=0.0)
    wait = waiting(room)
    await room.run(wait)
    assert room.placed == [] and wait.state == PEER and room.asks == 1


async def test_with_the_other_laptop_never_there_the_solo_face_opens_after_the_wait(caplog):
    caplog.set_level(logging.INFO, "arvex")
    room = Room()
    wait = waiting(room)
    await room.run(wait)
    assert room.placed == [(60.0, True)] and wait.state == SOLO
    assert [r.message for r in caplog.records] == ["Wake show: DILSHAN's ARVEX didn't answer in 60 s, so the face "
                                                    "opens here (solo)"]


async def test_the_wait_is_a_setting():
    room = Room()
    await room.run(waiting(room, wait=10.0))
    assert room.placed == [(10.0, True)]


async def test_a_leader_arriving_after_the_solo_face_closes_it_once(caplog):
    caplog.set_level(logging.INFO, "arvex")
    room = Room(peer_at=90.0)
    wait = waiting(room)
    await room.run(wait)
    assert room.placed == [(60.0, True), (90.0, False)] and wait.state == PEER and not wait.face_open
    said = [r.message for r in caplog.records]
    assert len(said) == 2 and "closes its face" in said[1]


@pytest.mark.parametrize("heartbeat", [False, True])
async def test_once_the_other_answered_a_missed_answer_never_reopens_the_face(heartbeat):
    room = Room(peer_at=90.0, peer_gone=95.0)  # one answer, then nothing (the leader keeps asking: heartbeat)
    wait = waiting(room)
    await room.run(wait, heartbeat)
    assert room.placed == [(60.0, True), (90.0, False)] and wait.state == PEER
    assert (room.now >= room.horizon) == heartbeat  # only the leader keeps pinging


async def test_the_face_owner_never_waits_and_keeps_pinging_for_the_follower():
    room = Room()  # the other laptop never answers
    wait = FaceWait("dilshan", True, 60.0, room.clock)
    await room.run(wait, heartbeat=True)
    assert wait.state == OWNER and room.placed == [] and room.asks > 50


async def test_a_check_that_raises_counts_as_no_answer_and_the_watcher_goes_on():
    room = Room()

    async def broken():
        room.asks += 1
        raise RuntimeError("odd socket error")

    wait = waiting(room)
    try:
        await watch(wait, broken, room.place, step=5.0, sleep=room.sleep)
    except _Horizon:
        pass
    assert room.placed == [(60.0, True)] and room.asks > 50


async def test_a_window_that_fails_to_open_is_tried_again_by_voice():
    room = Room(place_ok=False)
    wait = waiting(room)
    await room.run(wait)
    assert room.placed == [(60.0, True)] and not wait.face_open
    wait.place = room.place
    room.place_ok = True
    assert await wait.show_here()  # not "already here": no face is on screen
    assert wait.face_open and wait.state == HERE and room.placed[-1][1]


async def test_show_your_face_here_opens_it_at_once_and_a_late_leader_leaves_it():
    room = Room(peer_at=30.0)
    wait = waiting(room)
    wait.place = room.place
    assert await wait.show_here()
    assert room.placed == [(0.0, True)] and wait.state == HERE
    assert not await wait.show_here()  # already here
    await room.run(wait)
    assert room.placed == [(0.0, True)]  # asked for by voice, so it stays


async def test_said_while_the_watcher_closes_the_face_it_ends_open():
    room = Room()
    wait = waiting(room)
    wait.state, wait.face_open = SOLO, True
    wait.step(True)  # the other laptop answered: the watcher will close the face...
    assert wait.ask_here()  # ...but "show your face here" came first
    await settle_face(wait, room.place)
    assert room.placed == [] and wait.face_open


@pytest.mark.parametrize("state,want", [(OWNER, "route ends on this PC"), (WAITING, "waiting for DILSHAN"),
                                        (PEER, "on DILSHAN"), (SOLO, "DILSHAN's ARVEX didn't answer"),
                                        (HERE, "you asked")])
def test_where_is_your_face_says_which_pc_and_why_in_one_sentence(state, want):
    wait = FaceWait("dilshan", False)
    wait.state = state
    said = wait.where()
    assert want in said and said.count(".") == 1 and said.endswith(".")

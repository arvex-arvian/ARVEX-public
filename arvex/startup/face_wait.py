"""One face only, whichever laptop starts first (#1996, part of #1719).

With the joined wake show on, the route gives the face to one laptop (DILSHAN's TOP). That laptop opens it at once
and never waits. The other one starts with no face window, only its background screens, and keeps asking every
`STEP` seconds over the show's link (`face_peer.py`; started by `face_wait_start.py`): the leader pings the
follower, and the follower, which can't ask because only it listens, counts the leader's pings. The leader pings
even when it has the face, so a follower started after it hears it.

- No answer within `ARVEX_SHOW_PEER_WAIT` seconds (default 60): the solo face opens here, so a lone laptop works.
- An answer after that: this PC closes its face and goes back to background screens only.
- Once the other ARVEX has answered, the face here is settled for this run: a missed answer never brings it back.
  (The follower then stops checking; the leader keeps pinging only so the follower keeps hearing it.)
- "ARVEX, show your face here" opens it here at once, and it stays (`ask_here`).
- "Wake show off" on a waiting follower closes its link, so it hears nothing more and the solo face opens after the
  wait: with the show off this PC works on its own.

One log line for each change. The state has one owner, the event loop; `lock` keeps a voice command and the
watcher from moving the windows at the same time.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from typing import Any

log = logging.getLogger("arvex")

PEER_WAIT = 60.0
STEP = 5.0  # face_peer.HEARD_MS is three of these
WAITING, SOLO, PEER, HERE, OWNER = "waiting", "solo", "peer", "here", "owner"


class FaceWait:
    def __init__(self, owner: str, has_face: bool, wait: float = PEER_WAIT,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.owner, self.wait, self._clock = owner.upper() or "the other laptop", wait, clock
        self.state = OWNER if has_face else WAITING
        self.face_open = has_face
        self.started = clock()
        self.lock = asyncio.Lock()
        self.place: Callable[[bool], Awaitable[bool]] | None = None  # opens (True) or closes this PC's face

    @property
    def settled(self) -> bool:
        """True once nothing the other laptop does can change the face here."""
        return self.state not in (WAITING, SOLO)

    def step(self, peer_up: bool) -> bool:
        """One answer (or none) from the other laptop; True when the state changed."""
        was = self.state
        if self.state == WAITING and peer_up:
            self.state = PEER
            log.info("Wake show: %s's ARVEX answered, so the face stays there", self.owner)
        elif self.state == WAITING and self._clock() - self.started >= self.wait:
            self.state = SOLO
            log.info("Wake show: %s's ARVEX didn't answer in %.0f s, so the face opens here (solo)", self.owner,
                     self.wait)
        elif self.state == SOLO and peer_up:
            self.state = PEER
            log.info("Wake show: %s's ARVEX answered, so this PC closes its face and keeps its background screens",
                     self.owner)
        return self.state != was

    def ask_here(self) -> bool:
        """"Show your face here": False when it is already here (a face that failed to open is asked for again)."""
        if self.state in (SOLO, HERE, OWNER) and self.face_open:
            return False
        self.state = HERE
        log.info("Wake show: opening the face here, as asked")
        return True

    async def show_here(self) -> bool:
        """The voice command (`arvex/skills/face_here.py`): open the face here now; False when it already is.
        Whether it really opened is `face_open` afterwards."""
        if not self.ask_here():
            return False
        if self.place is not None:
            await settle_face(self, self.place)
        return True

    def where(self) -> str:
        return {OWNER: "My face is here, because the wake show's route ends on this PC.",
                WAITING: f"No face here yet: I'm waiting for {self.owner}'s ARVEX, which has it in the wake show.",
                PEER: f"My face is on {self.owner}, because the wake show's route ends there.",
                SOLO: f"My face is here, because {self.owner}'s ARVEX didn't answer.",
                HERE: "My face is here, because you asked for it."}[self.state]


async def settle_face(wait: FaceWait, place: Callable[[bool], Awaitable[bool]]) -> None:
    """Open or close this PC's face to match `wait.state`, once, under the lock."""
    async with wait.lock:
        want = wait.state in (SOLO, HERE, OWNER)
        if want != wait.face_open and await place(want):
            wait.face_open = want


async def watch(wait: FaceWait, ask: Callable[[], Awaitable[bool]], place: Callable[[bool], Awaitable[bool]],
                heartbeat: bool = False, step: float = STEP,
                sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep) -> None:
    """Ask every `step` s until the face is settled; with `heartbeat` (the leader) keep asking, so the follower
    keeps hearing it."""
    while heartbeat or not wait.settled:
        try:
            up = await ask()
        except Exception as exc:  # noqa: BLE001 - one failed check counts as no answer; the watcher goes on
            log.debug("Wake show: asking the other laptop failed (%s)", type(exc).__name__)
            up = False
        if wait.step(up):  # only on a change: a window that failed to move isn't retried every step
            await settle_face(wait, place)
        await sleep(step)

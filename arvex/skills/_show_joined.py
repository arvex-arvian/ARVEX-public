"""The leader's screens for the room show (#1719 part C2): `JoinedScreens` wraps this PC's `SandScreens` and the
signed `LeaderLink`, so the sand plays on all six displays when the follower (DILSHAN) answers, and solo when not.

- `peer_check` sends a signed `show_hello` (route sha256 and runner version) and waits at most 0.8 s for the
  follower's signed `show_hello_ok`; `compare_route` judges it ("route mismatch on DILSHAN", "follower
  unreachable", ...). A new check first stops a follower show still playing; that stop counts against the 0.8 s.
- `play(solo=False)` sends `show_play` twice (same play id, fresh nonces) naming that hello, with a relative
  `start_in_ms` less half the hello's round trip, so both laptops start together without a shared clock; then this
  PC plays the joined timeline. A send that fails plays solo here.
- `stop` sends `show_stop` twice, then ends this PC's sand. Nothing here touches the lights or the desk.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import time
from collections.abc import Callable
from typing import Any

from ._sand_model import OVERRUN_S
from ._sand_route import show_model
from ._show_link import RUNNER, PeerCheck, compare_route, hello, route_sha256
from ._show_ports import PEER_TIMEOUT, Which
from ._show_screens import SandScreens
from ._show_udp import LeaderLink, now_ms
from ._show_wire import stamp

log = logging.getLogger("arvex.room_show")

SEND_TIMEOUT = 0.5  # a play or stop that can't go out in this long is given up (stop must clear DILSHAN in 500 ms)
DARK_MAX_MS = 60_000  # the follower clears itself after this long, whatever happens (#1996)
SLEEP_FADE_MS = 6000  # web/screen.css fades this PC's side screens as long
DARK_TRIES, SLEEP_TRIES = 3, 10  # after a quiet half hour the tailnet drops the first packets (24 Nov)
COPIES = 2  # UDP may drop one; the follower ignores the second copy of a play by its id
# The hello always gets at least this long, even after a slow stop. A stop takes at most SEND_TIMEOUT, so the stop
# plus the shortest hello still ends inside the caller's PEER_TIMEOUT + 0.5 s.
MIN_HELLO_S = 0.2
NO_SOCKET = PeerCheck(False, "the show link can't open on ARVEX_SHOW_BIND", push=False)


class JoinedScreens:
    def __init__(self, local: SandScreens, link: LeaderLink, clock: Callable[[], int] = now_ms,
                 mono: Callable[[], float] = time.monotonic) -> None:
        self.local, self.link, self._clock, self._mono = local, link, clock, mono
        self.sha = route_sha256(local.cfg) if local.cfg is not None else ""
        self._hello: str | None = None  # the nonce of the hello the follower just accepted
        self._rtt_ms = 0
        self._asleep: str | None = None  # the id of the follower's sleep, until it is woken or stopped
        self._dark: str | None = None  # the id of the follower's dark, until it is cleared
        self._play: str | None = None  # the id of the follower's show, until it is stopped
        self._until = 0.0  # when the follower's show is over by itself (its own watchdog included)

    @property
    def peer_tries(self) -> int:
        """How often a play's hello is asked: a follower this PC put to sleep must be woken, so it gets a few."""
        return 5 if self._asleep is not None else 1

    @property
    def available(self) -> bool:
        return self.local.available

    async def peer_check(self, timeout: float = PEER_TIMEOUT) -> PeerCheck:
        began = self._mono()
        await self._stop_follower()  # a new show replaces the one the follower may still be playing
        self._hello = None
        msg = stamp(hello(self.sha, RUNNER), self._clock())
        started = self._mono()
        left = max(timeout - (started - began), MIN_HELLO_S)  # the stop counts against the hello's wait
        try:
            reply = await self.link.ask(msg, "show_hello_ok", left)
        except OSError as exc:
            log.warning("Room show: the show link can't open (%s), so the sand plays solo", type(exc).__name__)
            return NO_SOCKET
        check = compare_route(self.sha, RUNNER, reply)
        if check.ok:
            self._hello, self._rtt_ms = msg["nonce"], round((self._mono() - started) * 1000)
        return check

    async def _knock(self, tries: int, what: str) -> bool:
        """The hello again while nothing answers: the first packets over an idle tailnet path get lost."""
        check = NO_SOCKET
        for _ in range(tries):
            check = await self.peer_check()
            if check.ok or check.reason != "follower unreachable":
                break
        if not check.ok:
            log.warning("Room show: the other PC's screens don't %s (%s)", what, check.reason)
        return check.ok

    async def play(self, show: Which, start_in_ms: int, solo: bool) -> float:
        accepted, self._hello = self._hello, None  # one play per hello
        if not solo and accepted is None:
            solo = True
        if not solo:
            solo = not await self._play_follower(show, start_in_ms, accepted)
        if solo:
            await self._wake_follower()  # no play reached it, so its screens would stay black
        self._asleep = None
        return await self.local.play(show, start_in_ms, solo)

    async def _wake_follower(self) -> None:
        asleep, self._asleep = self._asleep, None
        if asleep is not None:
            await self._send({"type": "show_stop", "id": asleep})

    async def stop(self) -> None:
        await self._wake_follower()
        await self._stop_follower()
        await self.local.stop()

    def busy(self) -> bool:
        return self.local.busy() or (self._play is not None and self._mono() < self._until)

    async def _play_follower(self, show: Which, start_in_ms: int, accepted: str | None) -> bool:
        play_id = secrets.token_hex(6)
        theirs = max(start_in_ms - self._rtt_ms // 2, 0)
        body = {"type": "show_play", "re": accepted, "id": play_id, "show": show, "start_in_ms": theirs}
        if not await self._send(body):
            return False
        total = show_model(self.local.cfg, show, (), True).total if self.local.cfg is not None else 0.0
        self._play, self._until = play_id, self._mono() + theirs / 1000 + total + OVERRUN_S
        log.info("Room show: DILSHAN joins the %s show (round trip %d ms, it starts in %d ms, here in %d ms)",
                 show, self._rtt_ms, theirs, start_in_ms)
        return True

    async def dark(self, on: bool) -> None:
        """The follower's screens black, or clear again, for the dark start (#1996). Best effort: no answer, no dark
        there. It uses up its own hello, so the play that follows asks again; the follower also clears by itself."""
        dark_id, self._dark = self._dark, None
        if not on:
            if dark_id is not None:
                await self._send({"type": "show_undark", "id": dark_id})
            return
        if not await self._knock(DARK_TRIES, "go dark"):
            return
        accepted, self._hello, new = self._hello, None, secrets.token_hex(6)
        if await self._send({"type": "show_dark", "re": accepted, "id": new, "max_ms": DARK_MAX_MS}):
            self._dark = new

    async def sleep(self) -> None:
        """The follower's screens go black until the next wake (24 Nov: no sand on sleep). Best effort. A later dark or
        play takes over the black there, so no stop is sent first."""
        if not await self._knock(SLEEP_TRIES, "go to sleep"):
            return
        accepted, self._hello, new = self._hello, None, secrets.token_hex(6)
        if await self._send({"type": "show_sleep", "re": accepted, "id": new, "fade_ms": SLEEP_FADE_MS}):
            self._asleep = new
            log.info("Room show: the other PC's screens go to sleep")

    async def follower_ready(self) -> bool:
        """Are the follower's windows up? True when it answers without saying (an older one), or not at all."""
        msg = stamp(hello(self.sha, RUNNER), self._clock())
        try:
            reply = await self.link.ask(msg, "show_hello_ok", PEER_TIMEOUT)
        except OSError:
            return True
        return reply is None or reply.get("ready") is not False

    async def _stop_follower(self) -> None:
        play_id, self._play = self._play, None
        if play_id is not None:
            await self._send({"type": "show_stop", "id": play_id})

    async def _send(self, body: dict[str, Any]) -> bool:
        try:
            await asyncio.wait_for(self.link.send([stamp(body, self._clock()) for _ in range(COPIES)]), SEND_TIMEOUT)
        except (OSError, asyncio.TimeoutError) as exc:
            log.warning("Room show: couldn't send %s to DILSHAN (%s)", body["type"], type(exc).__name__)
            return False
        return True

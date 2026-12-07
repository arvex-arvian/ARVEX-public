"""The desk from the other laptop (#1982): DILSHAN can lead the wake show and still move the desk on PRIVATE.

The desk bridge stays where it is, on PRIVATE's 127.0.0.1:8790: nothing about it is opened to the tailnet. Instead the
leading PC asks the desk owner over the room show's signed link (`_show_wire`: the shared `ARVEX_SHOW_KEY`, the peer's
address only, a 5 s window and single-use nonces, the same `LinkInbox` and no new port), and the desk owner runs the
move through its own gates.

This is the link layer only: nothing in the app builds a `DeskPeer` yet. The next part of #1982 wires it in. There the
leader must apply its own checks (no move on a phone or remote wake, the voice lock) before `ask_move`, and the owner's
`on_move` must apply its rules (`ARVEX_DESK_URL` set, tools not paused, `desk_press` allowed). The owner trusts any
correctly signed packet, so those gates are not optional.

- `desk_move` {preset, id}: only `m1`..`m4` (a preset tap, never `up`, `down` or `save`). Applied once per id (a second
  copy does nothing), answered with `desk_ok` {re, moved}.
- `desk_stop` {id}: stops any move at once, answered with `desk_ok` {re, stopped}. A stop is never rate-limited.
- A new `desk_move` within `MIN_MOVE_MS` of the last one is refused: answered with moved False.
- `on_move` / `on_stop` get `WORK_S`, a little under the leader's `REPLY_S`. Past that the answer is None.

Every message goes twice, 100 ms apart. A received message is never sent back. Nothing here ever speaks.
"""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Any

from ._show_udp import LinkInbox, now_ms
from ._show_wire import stamp

log = logging.getLogger("arvex.desk_peer")

PRESETS = ("m1", "m2", "m3", "m4")
COPY_GAP_S = 0.1
REPLY_S = 1.5
WORK_S = 1.2  # the owner's own move or stop, so its answer still reaches the leader within REPLY_S
MIN_MOVE_MS = 2000
SEEN_CAP, SEEN_MS = 32, 10_000
HOLD = "desk"

OnMove = Callable[[str], Awaitable[bool]]  # preset -> whether the desk owner moved
OnStop = Callable[[], Awaitable["bool | None"]]


class DeskPeer:
    def __init__(self, inbox: LinkInbox, on_move: OnMove, on_stop: OnStop, clock: Callable[[], int] = now_ms) -> None:
        self.inbox, self._on_move, self._on_stop, self._clock = inbox, on_move, on_stop, clock
        self._seen: OrderedDict[str, int] = OrderedDict()
        self._waits: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._last_move_ms: int | None = None
        self.sent = False  # whether the last ask went out: a None after it means late, not never sent
        self._jobs: set[asyncio.Task] = set()
        inbox.route("desk_", self.handle)

    async def start(self) -> bool:
        return await self.inbox.hold(HOLD)

    async def ask_move(self, preset: str) -> bool | None:
        """Ask the desk owner for a preset move; whether it moved, or None when it wasn't reached."""
        if preset not in PRESETS:
            raise ValueError(f"only {', '.join(PRESETS)} go across")
        return await self._ask({"type": "desk_move", "preset": preset, "id": secrets.token_hex(6)}, "moved")

    async def ask_stop(self) -> bool | None:
        return await self._ask({"type": "desk_stop", "id": secrets.token_hex(6)}, "stopped")

    async def stop_here(self) -> bool | None:
        """A stop on this PC: halts a move the other laptop asked for here. None when none was running."""
        return await self._on_stop()

    def handle(self, msg: dict[str, Any], now: int) -> None:
        """The inbox's `desk_` route: a packet from the other PC that passed the key, time and nonce checks."""
        kind, mid = msg["type"], msg.get("id")
        if kind == "desk_ok":
            answer = self._waits.get(msg["re"]) if isinstance(msg.get("re"), str) else None
            if answer is not None and not answer.done():
                answer.set_result(msg)
            return
        if not isinstance(mid, str) or not 0 < len(mid) <= 32 or not self._first(mid, now):
            return  # odd, or the second copy
        if kind == "desk_stop":
            self._spawn(self._reply(mid, "stopped", self._on_stop()))
            return
        if kind != "desk_move" or msg.get("preset") not in PRESETS:
            log.info("Desk link: dropped an odd message from the other laptop")
            return
        if self._last_move_ms is not None and 0 <= now - self._last_move_ms < MIN_MOVE_MS:
            log.info("Desk link: refused a second move within %d ms", MIN_MOVE_MS)
            self._answer(mid, "moved", False)
            return
        self._last_move_ms = now
        self._spawn(self._reply(mid, "moved", self._on_move(msg["preset"])))

    async def close(self) -> None:
        self.inbox.release(HOLD)
        for job in list(self._jobs):
            job.cancel()
        for answer in self._waits.values():
            answer.cancel()

    async def _ask(self, msg: dict[str, Any], field: str) -> bool | None:
        self.sent = self.inbox.send([stamp(msg, self._clock())])
        if not self.sent:
            log.info("Desk link: the other laptop wasn't reached (this PC's link isn't open)")
            return None
        answer: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._waits[msg["id"]] = answer
        self._spawn(self._second_copy(msg))
        try:
            reply = await asyncio.wait_for(answer, REPLY_S)
        except asyncio.TimeoutError:
            log.info("Desk link: no answer from the desk's laptop within %.1f s", REPLY_S)
            return None
        finally:
            self._waits.pop(msg["id"], None)
        value = reply.get(field)
        return value if isinstance(value, bool) else None

    async def _second_copy(self, msg: dict[str, Any]) -> None:
        await asyncio.sleep(COPY_GAP_S)
        self.inbox.send([stamp(msg, self._clock())])

    async def _reply(self, mid: str, field: str, work: Awaitable[Any]) -> None:
        try:
            done = await asyncio.wait_for(work, WORK_S)
        except asyncio.TimeoutError:
            log.warning("Desk link: the desk didn't answer within %.1f s", WORK_S)
            done = None
        self._answer(mid, field, done)

    def _answer(self, mid: str, field: str, done: Any) -> None:
        self.inbox.send([stamp({"type": "desk_ok", "re": mid, field: done if isinstance(done, bool) else None},
                               self._clock())])

    def _first(self, mid: str, now: int) -> bool:
        for old in [i for i, until in self._seen.items() if until < now]:
            del self._seen[old]
        if mid in self._seen:
            return False
        self._seen[mid] = now + SEEN_MS
        while len(self._seen) > SEEN_CAP:
            self._seen.popitem(last=False)
        return True

    def _spawn(self, coro) -> None:
        task = asyncio.get_running_loop().create_task(coro, name="arvex-desk-peer")
        self._jobs.add(task)
        task.add_done_callback(self._jobs.discard)
        task.add_done_callback(lambda t: t.cancelled() or t.exception() is None or log.warning(
            "Desk link: a step failed (%s)", type(t.exception()).__name__))


"""The room show's UDP link between the two laptops (#1719 part C2): signed packets (`_show_wire.py`) on the
tailnet only.

- `LeaderLink` (PRIVATE) opens a socket on `ARVEX_SHOW_BIND`, port 0, for each exchange and closes it after, so
  the leader keeps no port open. Replies count only from the peer's show port, signed, and naming our hello.
- `LinkInbox` listens on `ARVEX_SHOW_BIND:ARVEX_SHOW_PORT` only, never `0.0.0.0`, and only while something holds
  it: the follower (DILSHAN) while the wake show is on (`FollowerLink`), and game mode on either PC (#1944 part 2,
  `_mode_link.py`). Every packet goes through `open_packet`; only good ones reach a handler, whose reply is signed
  and sent back to the sender.

Sockets come from `endpoint` (asyncio's datagram endpoint), so tests use a fake network.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from ._show_wire import DropNote, LinkSettings, NonceStore, open_packet, seal

log = logging.getLogger("arvex.room_show")

OPEN_TIMEOUT = 2.0
Addr = tuple[Any, ...]
Handler = Callable[[dict[str, Any], int], "dict[str, Any] | None"]
Endpoint = Callable[[Callable[[], asyncio.DatagramProtocol], tuple[str, int]], Awaitable[tuple[Any, Any]]]


def now_ms() -> int:
    return round(time.time() * 1000)


async def udp_endpoint(factory: Callable[[], asyncio.DatagramProtocol], local: tuple[str, int]) -> tuple[Any, Any]:
    return await asyncio.get_running_loop().create_datagram_endpoint(factory, local_addr=local)


class _Inbox(asyncio.DatagramProtocol):
    def __init__(self, got: Callable[[bytes, Addr], None]) -> None:
        self._got = got

    def datagram_received(self, data: bytes, addr: Addr) -> None:
        self._got(data, addr)

    def error_received(self, exc: Exception) -> None:
        log.debug("Room show: the show link had a socket error (%s)", type(exc).__name__)


class LeaderLink:
    def __init__(self, cfg: LinkSettings, endpoint: Endpoint | None = None,
                 clock: Callable[[], int] = now_ms) -> None:
        self.cfg, self._endpoint, self._clock = cfg, endpoint or udp_endpoint, clock
        self._nonces, self._drops = NonceStore(), DropNote()

    async def ask(self, msg: dict[str, Any], want: str, timeout: float) -> dict[str, Any] | None:
        """Send `msg` and wait up to `timeout` s in all for the peer's signed `want` naming it; None if none came.
        Raises OSError when the socket can't open (ARVEX_SHOW_BIND isn't this PC's address)."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        answer: asyncio.Future[dict[str, Any]] = loop.create_future()

        def got(data: bytes, addr: Addr) -> None:
            if addr[1] != self.cfg.port:
                return self._drops("wrong sender")
            reply, why = open_packet(data, str(addr[0]), self.cfg.peer, self.cfg.key, self._clock(), self._nonces)
            if reply is None:
                return self._drops(why)
            if reply.get("type") == want and reply.get("re") == msg["nonce"] and not answer.done():
                answer.set_result(reply)

        try:
            transport, _ = await asyncio.wait_for(self._endpoint(lambda: _Inbox(got), (self.cfg.bind, 0)), timeout)
        except asyncio.TimeoutError:
            return None
        try:
            transport.sendto(seal(msg, self.cfg.key), (self.cfg.peer, self.cfg.port))
            return await asyncio.wait_for(answer, max(deadline - loop.time(), 0.0))
        except asyncio.TimeoutError:
            return None
        finally:
            transport.close()

    async def send(self, msgs: Sequence[dict[str, Any]]) -> None:
        """Send each of `msgs` once (copies of one message, each with its own nonce); no answer expected."""
        transport, _ = await asyncio.wait_for(self._endpoint(lambda: _Inbox(lambda d, a: None), (self.cfg.bind, 0)),
                                              OPEN_TIMEOUT)
        try:
            for msg in msgs:
                transport.sendto(seal(msg, self.cfg.key), (self.cfg.peer, self.cfg.port))
        finally:
            transport.close()


class LinkInbox:
    """This PC's one socket on `ARVEX_SHOW_BIND:ARVEX_SHOW_PORT`. It is open while any reason holds it ("show": the
    follower while the wake show is on; "mode": game mode on both PCs, #1944). A good packet goes to the handler
    whose prefix its type starts with; a type with no handler here is dropped, so the leader, which routes only
    `mode_`, never takes a `show_` packet. A handler's reply is signed and sent back to the sender."""

    def __init__(self, cfg: LinkSettings, endpoint: Endpoint | None = None, clock: Callable[[], int] = now_ms) -> None:
        self.cfg, self._endpoint, self._clock = cfg, endpoint, clock
        self._nonces, self._drops = NonceStore(), DropNote()
        self._routes: dict[str, Handler] = {}
        self._holds: set[str] = set()
        self._transport: Any = None
        self._opening = asyncio.Lock()

    @property
    def listening(self) -> bool:
        return self._transport is not None

    def route(self, prefix: str, handler: Handler) -> None:
        self._routes[prefix] = handler

    async def hold(self, reason: str) -> bool:
        """Listen on the tailnet address for `reason`; False (one log line) when it can't."""
        self._holds.add(reason)
        async with self._opening:  # set-up and a voice switch at once must not bind the port twice
            if self._transport is not None:
                return True
            if reason not in self._holds:  # let go while waiting for the lock
                return False
            endpoint = self._endpoint or udp_endpoint
            try:
                transport, _ = await asyncio.wait_for(endpoint(lambda: _Inbox(self._got),
                                                               (self.cfg.bind, self.cfg.port)), OPEN_TIMEOUT)
            except (OSError, asyncio.TimeoutError) as exc:
                log.warning("Room show: can't listen to the other laptop, ARVEX_SHOW_BIND or ARVEX_SHOW_PORT can't "
                            "be used (%s)", type(exc).__name__)
                return False
            if not self._holds:  # let go while the port was opening ("wake show off"): don't keep it
                transport.close()
                return False
            self._transport = transport
        log.info("Room show: listening to the other laptop on UDP port %d (%s)", self.cfg.port, reason)
        return True

    def release(self, reason: str) -> None:
        """`reason` no longer needs the socket; it closes once nothing holds it."""
        self._holds.discard(reason)
        if self._holds:
            return
        transport, self._transport = self._transport, None
        if transport is not None:
            transport.close()
            log.info("Room show: stopped listening to the other laptop")

    def send(self, msgs: Sequence[dict[str, Any]]) -> bool:
        """Send `msgs` to the peer's inbox from this one, so its replies come back here. False when not listening."""
        if self._transport is None:
            return False
        for msg in msgs:
            self._transport.sendto(seal(msg, self.cfg.key), (self.cfg.peer, self.cfg.port))
        return True

    def _got(self, data: bytes, addr: Addr) -> None:
        msg, why = open_packet(data, str(addr[0]), self.cfg.peer, self.cfg.key, self._clock(), self._nonces)
        if msg is None:
            return self._drops(why)
        handler = next((h for prefix, h in self._routes.items() if msg["type"].startswith(prefix)), None)
        if handler is None:
            return self._drops("not taken on this PC")
        try:
            reply = handler(msg, self._clock())
        except Exception as exc:  # one bad packet never ends the link
            log.warning("Room show: a packet from the other laptop failed (%s)", type(exc).__name__)
            return
        if reply is not None and self._transport is not None:
            self._transport.sendto(seal(reply, self.cfg.key), addr)


class FollowerLink(LinkInbox):
    """The inbox as the follower's room show alone uses it: `show_` packets, open while the wake show is on."""

    def __init__(self, cfg: LinkSettings, on_packet: Handler, endpoint: Endpoint | None = None,
                 clock: Callable[[], int] = now_ms) -> None:
        super().__init__(cfg, endpoint, clock)
        self.route("show_", on_packet)

    async def open(self) -> bool:
        return await self.hold("show")

    def close(self) -> None:
        self.release("show")


_SHARED: dict[tuple[str, int], LinkInbox] = {}  # tests start each one empty (conftest)


def shared_inbox(cfg: LinkSettings) -> LinkInbox:
    """The one inbox for this PC's address and port, shared by the room show and game mode (one socket)."""
    inbox = _SHARED.get((cfg.bind, cfg.port))
    if inbox is None or inbox.cfg != cfg:
        inbox = _SHARED[(cfg.bind, cfg.port)] = LinkInbox(cfg)
    return inbox

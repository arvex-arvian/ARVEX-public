"""Shared fakes for the room show's signed link (#1719 part C2): an in-memory UDP network, so no test opens a
real socket, and the settings both laptops use."""

import asyncio
import itertools

from arvex.skills._show_wire import LinkSettings

KEY = b"k" * 40
LEADER_IP, FOLLOWER_IP, PORT = "100.100.1.1", "100.100.2.2", 21401
LEADER = LinkSettings("leader", LEADER_IP, FOLLOWER_IP, PORT, KEY)
FOLLOWER = LinkSettings("follower", FOLLOWER_IP, LEADER_IP, PORT, KEY)


class FakeTransport:
    def __init__(self, net, addr):
        self.net, self.addr, self.closed = net, addr, False

    def sendto(self, data, addr):
        self.net.sent.append((self.addr, addr, data))
        if self.net.drop:
            self.net.drop -= 1
            return
        proto = self.net.bound.get(addr)
        if proto is not None:
            asyncio.get_running_loop().call_later(self.net.delay, proto.datagram_received, data, self.addr)

    def close(self):
        self.closed = True
        self.net.bound.pop(self.addr, None)


class FakeNet:
    """Datagrams go to whatever is bound at the address, after `delay` s; `drop` loses the next n sends."""

    def __init__(self, delay=0.0):
        self.bound, self.sent, self.binds, self.delay, self.drop = {}, [], [], delay, 0
        self._ports = itertools.count(50000)
        self.refuse = False

    async def endpoint(self, factory, local):
        self.binds.append(local)
        if self.refuse:
            raise OSError("the address is not on this PC")
        ip, port = local
        addr = (ip, port or next(self._ports))
        if addr in self.bound:
            raise OSError("in use")
        proto = factory()
        transport = FakeTransport(self, addr)
        self.bound[addr] = proto
        proto.connection_made(transport)
        return transport, proto

    def inject(self, data, sender, to=(FOLLOWER_IP, PORT)):
        """A datagram from anyone, straight to the socket at `to`."""
        self.bound[to].datagram_received(data, sender)

    def types_to(self, ip):
        import json

        return [json.loads(json.loads(d)["b"])["type"] for _, (to_ip, _p), d in self.sent if to_ip == ip]


async def wait_for(predicate, timeout=3.0):
    """Wait on the result, not a fixed number of loop turns: the sand's monitor read hops to a thread, and on a busy
    PC that hop alone can outlast a short fixed wait (#1956, #2206). A timeout fails the test."""
    deadline = asyncio.get_running_loop().time() + timeout
    while not predicate():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.01)


def follower_tasks():
    """The follower's plays and stops still running (`ShowFollower` gives each one this name)."""
    return [t for t in asyncio.all_tasks() if t.get_name() == "arvex-room-show-follow" and not t.done()]


async def follower_idle(timeout=3.0):
    """Every play or stop the follower started has finished: the sign that nothing more will happen there. A play's
    or stop's error is raised here, so a crash fails the test where it happened."""
    deadline = asyncio.get_running_loop().time() + timeout
    while shows := follower_tasks():
        left = deadline - asyncio.get_running_loop().time()
        done, _ = await asyncio.wait(shows, timeout=max(left, 0.0))
        if not done:
            raise AssertionError("the follower's show never ended")
        for task in done:
            if not task.cancelled() and task.exception() is not None:
                raise task.exception()

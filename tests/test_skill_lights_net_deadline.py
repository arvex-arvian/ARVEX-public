"""#2201: the WLED lookup's deadline also holds when it passes while the connect is still going: no request is sent
once the time is up, so a slow reply that would start after it can't run on without a limit."""

import http.client
import socket
import threading
import time
from ipaddress import IPv4Address

from arvex.skills import _lights_net as N


class SlowConnect:
    """Connects only after the watchdog fired, and records whether a request was still sent."""
    made, requested = [], []

    def __init__(self, host, port, timeout):
        SlowConnect.made.append(timeout)
        self.sock = None

    def connect(self):
        self.watchdog_fired.wait(2)  # the deadline passes during the connect, before there is a socket

    def request(self, *args):
        SlowConnect.requested.append(args)

    def getresponse(self):
        raise AssertionError("must not read a reply after the deadline")

    def close(self):
        pass


def watched_cut(monkeypatch) -> threading.Event:
    """Runs the real `_cut` and then sets the returned event, so a test waits for the watchdog, not a fixed time."""
    fired = threading.Event()
    real_cut = N._cut

    def cut(conn, expired=None):
        real_cut(conn, expired)
        fired.set()

    monkeypatch.setattr(N, "_cut", cut)
    return fired


def test_a_deadline_during_the_connect_sends_nothing(monkeypatch):
    fired = watched_cut(monkeypatch)
    SlowConnect.watchdog_fired, SlowConnect.made, SlowConnect.requested = fired, [], []
    monkeypatch.setattr(N.http.client, "HTTPConnection", SlowConnect)
    assert N.info_mac(IPv4Address("192.168.1.100"), 0.2) is None
    assert fired.is_set() and SlowConnect.requested == []
    assert SlowConnect.made == [0.1]  # the connect's own timeout is half the deadline


def test_the_cut_marks_the_deadline_even_with_no_socket_yet():
    expired = threading.Event()
    N._cut(type("NoSock", (), {"sock": None})(), expired)
    assert expired.is_set()


def test_a_deadline_after_the_request_ends_the_wait_for_a_silent_device(monkeypatch):
    """The request is out and the device never answers: the watchdog's shutdown ends the read at the deadline,
    long before the socket's own (whole-deadline) read timeout would."""
    server = socket.create_server(("127.0.0.1", 0))
    port = server.getsockname()[1]
    stop = threading.Event()

    def silent():
        conn, _ = server.accept()
        with conn:
            conn.recv(1024)
            stop.wait(5)

    worker = threading.Thread(target=silent, daemon=True)
    worker.start()
    fired = watched_cut(monkeypatch)
    after_fired: list[float] = []

    class WaitsForTheDeadline(http.client.HTTPConnection):
        def getresponse(self):
            assert fired.wait(5)  # the deadline passes with the request sent and no reply yet
            started = time.monotonic()
            try:
                return super().getresponse()
            finally:
                after_fired.append(time.monotonic() - started)

    monkeypatch.setattr(N, "lan_host", lambda host: host)  # the test server is on loopback
    monkeypatch.setattr(N.http.client, "HTTPConnection",
                        lambda host, _port, timeout: WaitsForTheDeadline(host, port, timeout=timeout))
    try:
        assert N.info_mac(IPv4Address("127.0.0.1"), 2.0) is None
        assert after_fired and after_fired[0] < 1.0  # the shut socket ends the read; its own timeout is 2 s
    finally:
        stop.set()
        worker.join(2)
        server.close()

"""ARVEX link (#2000): a fake ARVEX, loopback only; nothing is opened or closed. Wrong key, wrong sender, replay,
and the lease that closes PRIVATE when DILSHAN's ARVEX stops."""
import json
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "arvex-link"))
import arvex_link as al  # noqa: E402
import arvex_link_wire as wire  # noqa: E402

KEY = b"k" * 40
PEER = "127.0.0.1"


class FakeArvex:
    def __init__(self):
        self.calls, self.up = [], False

    def open(self):
        self.calls.append("open")
        self.up = True
        return "opening"

    def close(self):
        self.calls.append("close")
        self.up = False
        return "closed (2 processes)"

    def listening(self):
        return self.up


@pytest.fixture(autouse=True)
def _log(tmp_path, monkeypatch):
    monkeypatch.setattr(wire, "LOG", tmp_path / "log")


@pytest.fixture
def server():
    return al.Server({PEER}, KEY, FakeArvex())


def test_open_close_and_status(server):
    for verb in ("open", "close", "status"):
        reply = al.unseal(server.handle(al.seal({"verb": verb}, KEY), PEER), KEY)
        assert reply["said"]
    assert server.arvex.calls == ["open", "close"]
    assert KEY.decode() not in wire.LOG.read_text()


def test_a_copy_is_done_once(server):
    p = al.seal({"verb": "open"}, KEY)
    assert server.handle(p, PEER) and server.handle(p, PEER) is None
    assert server.arvex.calls == ["open"]


@pytest.mark.parametrize("case", ["other key", "other address", "stale", "verb", "junk", "show packet", "tampered"])
def test_everything_else_is_refused(server, case, monkeypatch):
    p, ip = al.seal({"verb": "open"}, KEY), PEER
    if case == "other key":
        p = al.seal({"verb": "open"}, b"x" * 40)
    elif case == "other address":
        ip = "100.1.1.1"
    elif case == "stale":
        real = time.time
        monkeypatch.setattr(wire.time, "time", lambda: real() + 11)
    elif case == "verb":
        p = al.seal({"verb": "__init__"}, KEY)
    elif case == "junk":
        p = b"\xff{"
    elif case == "show packet":
        monkeypatch.setattr(wire, "PREFIX", b"arvex-show-v1\n")
        p = al.seal({"verb": "open"}, KEY)
        monkeypatch.setattr(wire, "PREFIX", b"arvex-link-v1\n")
    elif case == "tampered":
        outer = json.loads(p)
        outer["b"] = outer["b"].replace("open", "close")
        p = json.dumps(outer).encode()
    assert server.handle(p, ip) is None and server.arvex.calls == []


def test_a_second_open_soon_starts_nothing(monkeypatch, tmp_path):
    a = al.Arvex(tmp_path, PEER)
    monkeypatch.setattr(a, "_powershell", lambda s: "0")
    started = []
    monkeypatch.setattr(a, "_black", lambda: None)
    import arvex_link_pc

    monkeypatch.setattr(arvex_link_pc.subprocess, "Popen", lambda *x, **k: started.append(x))
    assert [a.open(), a.open()] == ["opening", "already opening"] and len(started) == 1
    a.opened = float("-inf")
    monkeypatch.setattr(a, "_powershell", lambda s: "2")
    assert a.open() == "already open"
    monkeypatch.setattr(a, "_powershell", lambda s: "")
    assert a.open().startswith("couldn't check") and len(started) == 1


def test_over_a_real_loopback_socket(server):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind((PEER, 0))
    port = s.getsockname()[1]

    def loop():
        for _ in range(2):
            data, addr = s.recvfrom(2048)
            reply = server.handle(data, addr[0])
            if reply:
                s.sendto(reply, addr)

    threading.Thread(target=loop, daemon=True).start()
    got = al.ask("open", PEER, PEER, KEY, port, 3.0)
    assert got["said"] == "opening" and got["listening"] and server.arvex.calls == ["open"]
    s.close()


def test_the_close_pattern_only_matches_arvex():
    import re
    rx = re.compile(r"-m arvex(\s|\.|$)")
    assert rx.search("pythonw.exe -m arvex") and rx.search("python -m arvex.skills._black_main")
    assert not rx.search("pythonw arvex_link.py serve") and not rx.search("python -m arvexother")
    assert not rx.search("pythonw tools\\game_link.py")


# ------------------------------------------------------------------ the lease (#2000: a crash on DILSHAN)

def test_renew_holds_the_lease_and_silence_closes_arvex_here():
    now = [0.0]
    server = al.Server({PEER}, KEY, FakeArvex(), clock=lambda: now[0])
    server.handle(al.seal({"verb": "open"}, KEY), PEER)
    assert server.check_lease() is None  # an open alone sets no lease: an older DILSHAN keeps today's behaviour
    reply = al.unseal(server.handle(al.seal({"verb": "renew"}, KEY), PEER), KEY)
    assert reply["said"] == "renewed"
    now[0] += al.LEASE_S - 1
    assert server.check_lease() is None and server.arvex.calls == ["open"]
    server.handle(al.seal({"verb": "renew"}, KEY), PEER)
    now[0] += al.LEASE_S + 1
    assert server.check_lease() == "closed (2 processes)" and server.arvex.calls == ["open", "close"]
    assert server.check_lease() is None  # once


def test_a_close_ends_the_lease():
    now = [0.0]
    server = al.Server({PEER}, KEY, FakeArvex(), clock=lambda: now[0])
    server.handle(al.seal({"verb": "renew"}, KEY), PEER)
    server.handle(al.seal({"verb": "close"}, KEY), PEER)
    now[0] += al.LEASE_S * 2
    assert server.check_lease() is None and server.arvex.calls == ["close"]


def test_a_renew_from_a_stranger_or_a_replay_does_nothing():
    server = al.Server({PEER}, KEY, FakeArvex(), clock=lambda: 0.0)
    assert server.handle(al.seal({"verb": "renew"}, KEY), "100.1.1.1") is None and server.lease_until is None
    assert server.handle(al.seal({"verb": "renew"}, b"x" * 40), PEER) is None and server.lease_until is None
    p = al.seal({"verb": "renew"}, KEY)
    server.handle(p, PEER)
    first = server.lease_until
    assert server.handle(p, PEER) is None and server.lease_until == first


def test_keepalive_renews_while_arvex_runs_then_closes_once():
    states = iter([True, True, True, False])  # the first one ends the wait for ARVEX here
    sent = []

    def send(verb):
        sent.append(verb)
        return {"said": "closed (3 processes)"} if verb == "close" else {"said": "renewed"}

    assert al.keepalive(lambda: next(states), send, sleep=lambda s: None) == "closed (3 processes)"
    assert sent == ["renew", "renew", "close"]


def test_a_failed_lease_close_never_ends_the_helper():
    now = [0.0]
    arvex = FakeArvex()

    def slow_close():
        raise subprocess.TimeoutExpired("powershell", 20)  # Get-CimInstance hanging

    arvex.close = slow_close
    server = al.Server({PEER}, KEY, arvex, clock=lambda: now[0])
    server.handle(al.seal({"verb": "renew"}, KEY), PEER)
    now[0] += al.LEASE_S + 1
    assert server.check_lease() == "failed (TimeoutExpired)"
    assert "failed (TimeoutExpired)" in wire.LOG.read_text()
    assert al.unseal(server.handle(al.seal({"verb": "status"}, KEY), PEER), KEY)["said"] == "ok"


def test_a_failed_lease_close_is_tried_again():
    now = [0.0]
    arvex = FakeArvex()
    real_close, tries = arvex.close, []

    def close_fails_once():
        tries.append(1)
        if len(tries) == 1:
            raise subprocess.TimeoutExpired("powershell", 20)
        return real_close()

    arvex.close = close_fails_once
    server = al.Server({PEER}, KEY, arvex, clock=lambda: now[0])
    server.handle(al.seal({"verb": "renew"}, KEY), PEER)
    now[0] += al.LEASE_S + 1
    assert server.check_lease() == "failed (TimeoutExpired)"
    now[0] += al.RETRY_S - 1
    assert server.check_lease() is None and len(tries) == 1
    now[0] += 2
    assert server.check_lease() == "closed (2 processes)" and arvex.calls == ["close"]
    assert server.check_lease() is None and len(tries) == 2  # once it worked, no more tries


def test_a_network_blip_never_ends_the_keepalive():
    states = iter([True, True, True, True, False])
    sent, fail = [], iter([True, False, False, True])

    def send(verb):
        sent.append(verb)
        if next(fail):
            raise OSError(10049, "address not available")  # Tailscale reconnecting
        return {"said": "renewed"}

    assert al.keepalive(lambda: next(states), send, sleep=lambda s: None) == "no answer"
    assert sent == ["renew", "renew", "renew", "close"]
    assert "keepalive: renew failed (OSError)" in wire.LOG.read_text()


def test_keepalive_waits_for_arvex_here_before_watching():
    states = iter([False, False, True, True, False])
    sent = []

    def send(verb):
        sent.append(verb)
        return {"said": verb}

    assert al.keepalive(lambda: next(states), send, sleep=lambda s: None, first_s=10, poll=2) == "close"
    assert sent == ["renew", "close"]


def test_keepalive_gives_up_waiting_when_arvex_never_starts():
    calls, sent = [], []

    def running():
        calls.append(1)
        return False

    al.keepalive(running, lambda verb: sent.append(verb), sleep=lambda s: None, first_s=10, poll=2)
    assert len(calls) == 6 and sent == ["close"]  # 5 waits of 2 s, then one look that closes PRIVATE


def test_unsure_checks_hold_the_lease_but_not_forever():
    sent = []
    al.keepalive(lambda: None, lambda verb: sent.append(verb), sleep=lambda s: None)
    assert sent == ["renew"] * (al.UNSURE_MAX - 1) + ["close"]
    states = iter([None, None, True, None, None, None, None, False])
    sent.clear()
    al.keepalive(lambda: next(states), lambda verb: sent.append(verb), sleep=lambda s: None)
    assert sent == ["renew"] * 6 + ["close"]  # True starts the count of unsure checks again


def test_running_here_says_when_it_is_unsure():
    assert al.running_here(lambda s: "2") is True
    assert al.running_here(lambda s: "0") is False
    assert al.running_here(lambda s: "") is None

    def broken(s):
        raise OSError("no powershell")

    assert al.running_here(broken) is None


def test_close_writes_the_stop_file_black_reads(monkeypatch, tmp_path):
    stop = tmp_path / "stop"
    monkeypatch.setenv("ARVEX_START_BLACK_STOP", str(stop))
    a = al.Arvex(tmp_path, PEER)
    monkeypatch.setattr(a, "_powershell", lambda s: "")
    assert a.close() == "already closed" and stop.read_text() == "stop"

"""The desk bridge's address check and HTTP client (#1664), with a fake aiohttp session: no network."""

import asyncio

import aiohttp
import pytest

from arvex.skills import _desk_bridge
from arvex.skills._desk_bridge import DeskBridge, allowed_url
from arvex.skills._desk_words import MAX_MS, MAX_NUDGE_MS, capped_ms, desk_stop_words

BASE = "http://127.0.0.1:8790"


@pytest.mark.parametrize("url, base", [
    ("http://127.0.0.1:8790", BASE),
    ("http://127.0.0.1:8790/", BASE),
    (" http://10.0.0.7 ", "http://10.0.0.7"),
    ("http://172.16.0.1:80", "http://172.16.0.1:80"),
    ("http://172.31.255.254:8790", "http://172.31.255.254:8790"),
    ("http://192.168.1.40:8790", "http://192.168.1.40:8790"),
])
def test_loopback_and_home_network_addresses_are_allowed(url, base):
    assert allowed_url(url) == base


@pytest.mark.parametrize("url", [
    "http://8.8.8.8:8790",  # public
    "http://172.32.0.1:8790",  # just past 172.16/12
    "http://169.254.1.1",  # link-local
    "http://100.64.0.1",  # carrier-grade NAT
    "http://localhost:8790",  # a hostname: DNS could point it anywhere
    "http://desk.lan",
    "https://127.0.0.1:8790",
    "ftp://127.0.0.1",
    "http://user:pw@127.0.0.1:8790",
    "http://127.0.0.1@8.8.8.8",
    "http://127.0.0.1:8790/press?b=up",
    "http://127.0.0.1:8790/bridge",
    "http://127.0.0.1:99999",
    "http://[::1]:8790",
    "127.0.0.1:8790",
    "",
])
def test_anything_else_is_refused(url):
    assert allowed_url(url) is None


class FakeResponse:
    def __init__(self, status):
        self.status = status

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    """Stands in for aiohttp.ClientSession. `outcome` is a status, an exception to raise, or "hang"."""

    def __init__(self, outcome, calls, timeout):
        self.outcome, self.calls, self.timeout = outcome, calls, timeout
        self.headers = calls.headers if hasattr(calls, "headers") else []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    def get(self, url, params=None, allow_redirects=True, headers=None):
        self.calls.append((url, dict(params or {}), allow_redirects, self.timeout))
        self.headers.append(headers)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        if self.outcome == "hang":
            return Hang()
        return FakeResponse(self.outcome)


class Hang(FakeResponse):
    def __init__(self):
        super().__init__(200)

    async def __aenter__(self):
        await asyncio.sleep(3600)


def bridge(outcome=200):
    calls = []
    return DeskBridge(BASE, lambda timeout: FakeSession(outcome, calls, timeout)), calls


async def test_press_sends_the_button_and_capped_ms_with_no_redirects_and_no_save():
    desk, calls = bridge()
    assert await desk.press("up", 5000) is True
    assert await desk.press("m4", None) is True
    # the wait grows with the hold, since the bridge answers once the press is done (#1982)
    assert calls == [(BASE + "/press", {"b": "up", "ms": "2000"}, False, _desk_bridge.PRESS_TIMEOUT + 2.0),
                     (BASE + "/press", {"b": "m4"}, False, _desk_bridge.PRESS_TIMEOUT + 0.5)]
    assert all("save" not in params for _, params, _, _ in calls)


async def test_stop_calls_stop_with_its_short_timeout():
    desk, calls = bridge()
    assert await desk.stop() is True
    assert calls == [(BASE + "/stop", {}, False, _desk_bridge.STOP_TIMEOUT)]


@pytest.mark.parametrize("outcome", [aiohttp.ClientConnectionError("refused"), OSError("unreachable"), 500, 302])
async def test_a_bridge_that_is_down_or_says_no_is_one_false_with_no_retry(outcome, caplog):
    desk, calls = bridge(outcome)
    with caplog.at_level("WARNING", logger="arvex.skills._desk_bridge"):
        assert await desk.press("down", 1000) is False
    assert len(calls) == 1
    assert BASE not in caplog.text  # the address is never logged


async def test_a_press_cut_off_after_it_was_sent_gets_a_stop():
    desk, calls = bridge(aiohttp.ServerDisconnectedError())
    assert await desk.press("down", 1000) is False
    assert [c[0] for c in calls] == [BASE + "/press", BASE + "/stop"]


async def test_a_bridge_that_hangs_times_out(monkeypatch):
    monkeypatch.setattr(_desk_bridge, "PRESS_TIMEOUT", 0.05)
    monkeypatch.setattr(_desk_bridge, "STOP_TIMEOUT", 0.05)
    desk, calls = bridge("hang")
    assert await desk.press("up", 1000) is False  # no answer: it may have moved, so a /stop follows
    assert await desk.stop() is False
    assert [c[0] for c in calls] == [BASE + "/press", BASE + "/stop", BASE + "/stop"]


def test_ms_caps():
    assert capped_ms("up", 9000) == MAX_NUDGE_MS == 2000
    assert capped_ms("down", -5) == 0
    assert capped_ms("m2", 20000) == MAX_MS == 8000
    assert capped_ms("m2", None) is None


@pytest.mark.parametrize("text, kind", [
    ("desk stop", "desk"), ("stop the desk", "desk"), ("ARVEX, stop my desk now", "desk"), ("halt desk", "desk"),
    ("stop", "plain"), ("halt", "plain"), ("stop it", "plain"), ("ARVEX stop", "plain"), ("stop, stop", "plain"),
    ("stop the music", None), ("desk up", None), ("what is a desk stop", None), ("", None),
])
def test_stop_words(text, kind):
    assert desk_stop_words(text) == kind


def test_a_tailnet_bridge_needs_a_key():
    # #1982: DILSHAN reaches PRIVATE's desk bridge over the tailnet only with ARVEX_DESK_KEY
    from arvex.skills._desk_bridge import allowed_url
    assert allowed_url("http://100.64.0.9:8790") is None
    assert allowed_url("http://100.64.0.9:8790", keyed=True) == "http://100.64.0.9:8790"
    assert allowed_url("http://8.8.8.8:8790", keyed=True) is None


class Calls(list):
    headers: list


TAILNET_BASE = "http://100.64.0.9:8790"


async def test_the_key_goes_in_its_header_only_when_set():
    for key, want in (("k" * 20, {_desk_bridge.KEY_HEADER: "k" * 20}), ("", None)):
        calls = Calls()
        calls.headers = []
        desk = DeskBridge(TAILNET_BASE, lambda timeout, calls=calls: FakeSession(200, calls, timeout), key=key)
        assert await desk.press("m4", None) is True
        assert await desk.stop() is True
        assert calls.headers == [want, want]


@pytest.mark.parametrize("base", [BASE, "http://192.168.1.40:8790", "http://10.0.0.7"])
async def test_a_home_network_bridge_never_gets_the_key(base):
    calls = Calls()
    calls.headers = []
    desk = DeskBridge(base, lambda timeout: FakeSession(200, calls, timeout), key="k" * 20)
    assert await desk.press("down", 1200) is True
    assert await desk.stop() is True
    assert calls.headers == [None, None]  # plain http on the Wi-Fi: the key would be sniffable
    assert calls[0][3] == _desk_bridge.PRESS_TIMEOUT + 1.2


async def test_the_keyed_tailnet_bridge_gets_a_longer_press_wait():
    calls = []
    desk = DeskBridge(TAILNET_BASE, lambda timeout: FakeSession(200, calls, timeout), key="k" * 20)
    assert await desk.press("down", 1200) is True
    assert calls[0][3] == _desk_bridge.TAILNET_PRESS_TIMEOUT + 1.2

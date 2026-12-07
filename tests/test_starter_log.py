"""Every request to the starter gets a line in its log, refused ones too, with no token or query (#1968).
A fake clock and test clients: no network, no processes."""

from __future__ import annotations

import asyncio
import logging

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex.starter import REQUESTS_PER_MINUTE, START_GAP, create_starter_app
from arvex.starter_app import BUSY
from arvex.starter_log import FOLD_SECONDS, RequestLog, clean
from tests.test_starter import Clock, Launcher, headers, paired_token


@pytest.fixture
def lines(caplog):
    caplog.set_level(logging.INFO, logger="arvex.starter")
    return lambda: [r.getMessage() for r in caplog.records if r.name == "arvex.starter"]


def app_for(tmp_path, running=False, launcher=None, clock=None, version="abc123def456"):
    async def is_running() -> bool:
        return running

    return create_starter_app(launcher or Launcher(), is_running, phones_file=tmp_path / "phones.json",
                              clock=clock or Clock(), version=version)


async def send(app, *calls):
    async with TestClient(TestServer(app)) as client:
        return [(await client.request(method, path, headers=sent)).status for method, path, sent in calls]


def test_a_start_is_logged_as_started(tmp_path, lines):
    token = paired_token(tmp_path / "phones.json")
    assert asyncio.run(send(app_for(tmp_path), ("POST", "/api/start", headers(token)))) == [200]
    assert "POST /api/start 200 started" in lines()


def test_a_start_while_arvex_runs_is_logged_as_already_running(tmp_path, lines):
    token = paired_token(tmp_path / "phones.json")
    assert asyncio.run(send(app_for(tmp_path, running=True), ("POST", "/api/start", headers(token)))) == [200]
    assert "POST /api/start 200 already running" in lines()


def test_a_second_press_while_arvex_loads_is_logged_as_starting(tmp_path, lines):
    token = paired_token(tmp_path / "phones.json")
    calls = [("POST", "/api/start", headers(token))] * 2
    assert asyncio.run(send(app_for(tmp_path), *calls)) == [200, 200]
    assert "POST /api/start 200 starting" in lines()


def test_a_failed_launch_is_logged(tmp_path, lines):
    token = paired_token(tmp_path / "phones.json")
    app = app_for(tmp_path, launcher=Launcher(fail=True))
    assert asyncio.run(send(app, ("POST", "/api/start", headers(token)))) == [500]
    assert "POST /api/start 500 launch failed" in lines()


def test_a_start_without_a_token_is_logged_as_refused(tmp_path, lines):
    paired_token(tmp_path / "phones.json")
    assert asyncio.run(send(app_for(tmp_path), ("POST", "/api/start", headers("wrong-token")))) == [401]
    assert "POST /api/start 401 refused: no token" in lines()
    assert not any("wrong-token" in line for line in lines())


def test_another_host_is_logged_as_refused(tmp_path, lines):
    assert asyncio.run(send(app_for(tmp_path), ("POST", "/api/start", headers(host="evil.example")))) == [403]
    assert "POST /api/start 403 refused: host/origin" in lines()


def test_an_unknown_path_and_method_are_logged(tmp_path, lines):
    calls = [("GET", "/nothing-here", headers()), ("GET", "/api/start", headers())]
    assert asyncio.run(send(app_for(tmp_path), *calls)) == [404, 405]
    assert "GET /nothing-here 404 not found" in lines() and "GET /api/start 405 method not allowed" in lines()


def test_too_many_tries_are_logged_as_rate_limited(tmp_path, lines):
    paired_token(tmp_path / "phones.json")
    calls = [("POST", "/api/start", headers())] * (REQUESTS_PER_MINUTE + 1)
    statuses = asyncio.run(send(app_for(tmp_path), *calls))
    assert statuses[-1] == 429 and "POST /api/start 429 rate-limited" in lines()


def test_the_query_string_and_headers_never_reach_the_log(tmp_path, lines):
    token = paired_token(tmp_path / "phones.json")
    asyncio.run(send(app_for(tmp_path), ("GET", "/api/status?token=s3cret-value", headers(token))))
    text = "\n".join(lines())
    assert "GET /api/status 200 closed" in text
    assert "s3cret" not in text and token not in text and "?" not in text


def test_status_returns_the_starters_version_and_keeps_the_old_fields(tmp_path):
    token = paired_token(tmp_path / "phones.json")

    async def go():
        async with TestClient(TestServer(app_for(tmp_path))) as client:
            return await (await client.get("/api/status", headers=headers(token))).json()

    assert asyncio.run(go()) == {"ok": True, "status": "closed", "version": "abc123def456"}


def test_the_app_is_busy_while_a_phone_start_loads(tmp_path):
    token = paired_token(tmp_path / "phones.json")
    clock = Clock()
    app = app_for(tmp_path, clock=clock)
    before = app[BUSY]()
    asyncio.run(send(app, ("POST", "/api/start", headers(token))))
    clock.now += START_GAP - 1
    during = app[BUSY]()
    clock.now += 2
    assert (before, during, app[BUSY]()) == (False, True, False)


@pytest.mark.parametrize("path, logged", [
    ("/x\n12:00:00 INFO arvex.starter: POST /api/start 200 started",
     "/x?12:00:00?INFO?arvex.starter:?POST?/api/start?200?started"),
    ("/" + "a" * 200, "/" + "a" * 60 + "..."),
    ("/café\r", "/caf??"),
])
def test_a_crafted_path_cant_fake_a_line(path, logged):
    assert clean(path) == logged and len(clean(path)) <= 64


def test_repeated_polls_share_a_line_a_minute_and_a_change_is_logged_at_once(lines):
    clock = Clock()
    requests = RequestLog(clock)
    for _ in range(21):  # a minute of polls, one every 3 s: the 21st comes a full minute after the first
        requests.note("GET", "/api/status", 200, "closed")
        clock.now += 3
    requests.note("GET", "/api/status", 200, "starting")  # a change: its own line straight away
    clock.now += 3
    requests.note("POST", "/api/start", 200, "started")  # never folded
    requests.note("POST", "/api/start", 200, "starting")
    requests.flush()
    assert lines() == [
        "GET /api/status 200 closed",
        f"GET /api/status 200 closed (and 19 more like it in the last {int(FOLD_SECONDS)} s)",
        "GET /api/status 200 starting",
        "POST /api/start 200 started",
        "POST /api/start 200 starting",
    ]


def test_folded_polls_are_counted_when_the_starter_stops(lines):
    clock = Clock()
    requests = RequestLog(clock)
    for _ in range(4):
        requests.note("GET", "/api/status", 401, "refused: no token")
        clock.now += 3
    requests.flush()
    assert lines() == ["GET /api/status 401 refused: no token",
                       "GET /api/status 401 refused: no token x3 in the last 12 s"]

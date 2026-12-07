"""The starter hands its port to a new starter on new code, and keeps serving when none comes up (#1968).
Real listening sockets on a free 127.0.0.1 port; the new starter, the port's holder and the sleep are fakes."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import subprocess
import time
from datetime import datetime, timedelta, timezone

import pytest
from aiohttp import web

from arvex import ports, starter_restart, starter_serve
from arvex.ports import FOREIGN, STARTER, Holder
from arvex.starter_app import BUSY
from arvex.starter_serve import Handover, serve, spawn, write_record

NEW_STARTER = Holder(77, "pythonw.exe", "pythonw -m arvex.starter --after 1", STARTER)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def answers(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=1).close()
    except OSError:
        return False
    return True


async def no_sleep(_seconds: float) -> None:
    return None


async def listening(port: int):
    async def hello(_request):
        return web.Response(text="hi")

    app = web.Application()
    app.router.add_get("/", hello)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", port)
    await site.start()
    return runner, site


def handover_run(holders, start=None, port=None):
    """Hand over once; returns (result, port answering afterwards, commands started)."""
    port = port or free_port()
    started: list[list[str]] = []
    looks = list(holders)

    def default_start(command, _env):
        started.append(command)

    async def go():
        runner, site = await listening(port)
        try:
            handover = Handover(runner, site, port, start=start or default_start,
                                holder=lambda _port: looks.pop(0) if looks else None, wait=3, look_every=1,
                                sleep=no_sleep)
            result = await handover("aaa", "bbb")
            return result, await asyncio.to_thread(answers, port)
        finally:
            await runner.cleanup()

    result, up = asyncio.run(go())
    return result, up, started


def test_a_new_starter_takes_the_port_and_this_one_leaves(caplog):
    caplog.set_level(logging.INFO, logger="arvex.starter")
    result, up, started = handover_run([None, NEW_STARTER])
    assert result is True and not up  # this process no longer listens: the new one has the port
    assert started and started[0][1:4] == ["-m", "arvex.starter", "--after"]
    assert "starter code changed (aaa → bbb), restarting" in caplog.text and "handed over to process 77" in caplog.text


def test_no_new_starter_means_the_old_one_listens_again(caplog):
    result, up, _ = handover_run([None, None, None])
    assert result is False and up  # the phone keeps its starter
    assert "new starter didn't come up; keeping aaa" in caplog.text


def test_a_new_starter_that_cant_start_rolls_back(caplog):
    def broken(_command, _env):
        raise OSError("no pythonw")

    result, up, _ = handover_run([], start=broken)
    assert result is False and up
    assert "Couldn't start the new starter (OSError)" in caplog.text and "keeping aaa" in caplog.text


@pytest.mark.parametrize("holder, said", [(NEW_STARTER, "handed over to process 77"),
                                          (Holder(5, "node.exe", "", FOREIGN), "The starter lost port")])
def test_a_port_taken_during_the_rollback_ends_this_starter(caplog, holder, said):
    caplog.set_level(logging.INFO, logger="arvex.starter")
    port = free_port()
    blocker = socket.socket()

    def takes_the_port(_command, _env):  # someone binds the port the moment it is free
        blocker.bind(("127.0.0.1", port))
        blocker.listen()

    try:
        result, _up, _ = handover_run([None, None, None, holder], start=takes_the_port, port=port)
    finally:
        blocker.close()
    assert result is True and said in caplog.text


def test_serve_listens_writes_the_record_and_closes_after_a_handover(tmp_path, monkeypatch):
    port, record = free_port(), tmp_path / "data" / "starter.json"
    seen = {}

    async def fake_watch(version, handover, busy):
        seen.update(version=version, up=await asyncio.to_thread(answers, port), busy=busy())
        assert isinstance(handover, Handover)

    monkeypatch.setattr(starter_serve, "watch", fake_watch)
    monkeypatch.setattr(starter_restart, "_last_launch", None)  # no launch from an earlier test counts as busy
    assert asyncio.run(serve(web.Application(), port, "abc123def456", record=record)) == 0
    saved = json.loads(record.read_text(encoding="utf-8"))
    assert seen == {"version": "abc123def456", "up": True, "busy": False}
    assert saved["pid"] == os.getpid() and saved["version"] == "abc123def456"
    assert not answers(port)


@pytest.mark.parametrize("phone_start, launched, expected", [
    (False, False, False),
    (True, False, True),  # the phone's start is in progress (starter_app's BUSY)
    (False, True, True),  # the lifeguard opened ARVEX a moment ago (launch_arvex notes it)
])
def test_the_watch_is_busy_during_any_launch(tmp_path, monkeypatch, phone_start, launched, expected):
    seen = []

    async def fake_watch(_version, _handover, busy):
        seen.append(busy())

    monkeypatch.setattr(starter_serve, "watch", fake_watch)
    monkeypatch.setattr(starter_restart, "_last_launch", time.monotonic() if launched else None)
    app = web.Application()
    app[BUSY] = lambda: phone_start
    assert asyncio.run(serve(app, free_port(), "abc", record=tmp_path / "s.json")) == 0
    assert seen == [expected]


def test_serve_on_a_taken_port_gives_the_bind_failed_code(tmp_path, monkeypatch, caplog):
    port = free_port()
    monkeypatch.setattr(ports, "holder", lambda _port: None)
    with socket.socket() as blocker:
        blocker.bind(("127.0.0.1", port))
        blocker.listen()
        assert asyncio.run(serve(web.Application(), port, None, record=tmp_path / "s.json")) == 1
    assert "Is it running already?" in caplog.text and not (tmp_path / "s.json").exists()


def test_the_record_and_a_failed_write(tmp_path, caplog):
    when = datetime(2026, 11, 23, 12, 11, 5, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    write_record(tmp_path / "starter.json", None, now=lambda: when)
    assert json.loads((tmp_path / "starter.json").read_text(encoding="utf-8")) == {
        "pid": os.getpid(), "version": None, "since": when.astimezone().isoformat(timespec="seconds")}
    (tmp_path / "file").write_text("", encoding="utf-8")
    write_record(tmp_path / "file" / "starter.json", "abc", now=lambda: when)  # its folder is a file
    assert "Couldn't write starter.json" in caplog.text


def test_the_new_starter_gets_no_window_and_the_environment_from_before_env(monkeypatch):
    calls = []
    monkeypatch.setattr(subprocess, "Popen", lambda command, **kwargs: calls.append((command, kwargs)))
    monkeypatch.setattr(subprocess, "DETACHED_PROCESS", 8, raising=False)
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    spawn(["pythonw", "-m", "arvex.starter"], {"PATH": "x"})
    (command, kwargs), = calls
    assert command == ["pythonw", "-m", "arvex.starter"] and kwargs["env"] == {"PATH": "x"}
    assert kwargs["creationflags"] == 8 | 0x08000000 and kwargs["close_fds"] is True

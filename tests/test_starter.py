import asyncio
import logging
import os
import re
import subprocess

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex import starter
from arvex.config import load_env_file
from arvex.phone import FACE_FILES, PHONE_WEB_DIR, PhoneDevices
from arvex.starter import (
    PHONE_PATHS,
    REQUESTS_PER_MINUTE,
    START_GAP,
    STATUS_PER_MINUTE,
    add_watchers,
    arvex_process_running,
    clashing_port,
    create_starter_app,
    is_arvex_command,
    port_open,
    run_bat_command,
)

TS_HOST = "pc.tail1234.ts.net"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Launcher:
    def __init__(self, fail: bool = False) -> None:
        self.calls = 0
        self.fail = fail

    def __call__(self) -> None:
        self.calls += 1
        if self.fail:
            raise OSError("no cmd.exe")


def paired_token(path) -> str:
    devices = PhoneDevices(path)
    token = devices.pair(devices.new_code(), "iPhone")
    devices.save()
    return token


async def run(app, *requests):
    """Each request is (headers); returns (status, json) for each, in order."""
    async with TestClient(TestServer(app)) as client:
        out = []
        for headers in requests:
            response = await client.post("/api/start", headers=headers)
            body = await response.json() if response.content_type == "application/json" else None
            out.append((response.status, body))
        return out


def headers(token: str | None = None, host: str = TS_HOST, origin: str | None = f"https://{TS_HOST}") -> dict:
    h = {"Host": host}
    if origin:
        h["Origin"] = origin
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


def make(tmp_path, running: bool = False, launcher: Launcher | None = None, clock: Clock | None = None):
    launcher = launcher or Launcher()
    state = {"running": running}

    async def is_running() -> bool:
        return state["running"]

    app = create_starter_app(launcher, is_running, phones_file=tmp_path / "phones.json", clock=clock or Clock())
    return app, launcher, state


def test_a_paired_phone_starts_arvex_once(tmp_path):
    token = paired_token(tmp_path / "phones.json")
    app, launcher, _ = make(tmp_path)
    results = asyncio.run(run(app, headers(token), headers(token)))
    assert results[0] == (200, {"ok": True, "started": True})
    assert results[1] == (200, {"ok": True, "starting": True})  # a second press doesn't start a second ARVEX
    assert launcher.calls == 1


def test_it_can_start_again_after_the_gap(tmp_path):
    token = paired_token(tmp_path / "phones.json")
    clock = Clock()
    app, launcher, _ = make(tmp_path, clock=clock)

    async def go():
        async with TestClient(TestServer(app)) as client:
            await client.post("/api/start", headers=headers(token))
            clock.now += START_GAP + 1  # ARVEX started and closed again since
            return await client.post("/api/start", headers=headers(token))

    response = asyncio.run(go())
    assert response.status == 200 and launcher.calls == 2


def test_nothing_starts_while_arvex_runs(tmp_path):
    token = paired_token(tmp_path / "phones.json")
    app, launcher, _ = make(tmp_path, running=True)
    assert asyncio.run(run(app, headers(token))) == [(200, {"ok": True, "running": True})]
    assert launcher.calls == 0


@pytest.mark.parametrize("token", [None, "not-a-paired-token"])
def test_without_a_paired_token_nothing_starts(tmp_path, token):
    paired_token(tmp_path / "phones.json")
    app, launcher, _ = make(tmp_path)
    [(status, _body)] = asyncio.run(run(app, headers(token)))
    assert status == 401 and launcher.calls == 0


def test_forgetting_the_phones_locks_the_starter_at_once(tmp_path):
    path = tmp_path / "phones.json"
    token = paired_token(path)
    devices = PhoneDevices(path)
    devices.load()
    devices.forget_all()
    devices.save()  # "forget my phones" at the PC, while the starter keeps running
    app, launcher, _ = make(tmp_path)
    [(status, _body)] = asyncio.run(run(app, headers(token)))
    assert status == 401 and launcher.calls == 0


def test_no_phones_file_means_no_start(tmp_path):
    app, launcher, _ = make(tmp_path)
    [(status, _body)] = asyncio.run(run(app, headers("anything")))
    assert status == 401 and launcher.calls == 0


@pytest.mark.parametrize("host, origin", [
    ("evil.example.com", None),  # DNS rebinding: a stranger's name pointed at this PC
    (TS_HOST, "https://evil.example.com"),  # another website calling from the phone's browser
    (TS_HOST, "http://pc.tail1234.ts.net"),  # not https
])
def test_other_hosts_and_origins_are_refused(tmp_path, host, origin):
    token = paired_token(tmp_path / "phones.json")
    app, launcher, _ = make(tmp_path)
    [(status, _body)] = asyncio.run(run(app, headers(token, host=host, origin=origin)))
    assert status == 403 and launcher.calls == 0


def test_refused_tries_are_capped_but_never_lock_out_a_paired_phone(tmp_path):
    token = paired_token(tmp_path / "phones.json")
    app, launcher, _ = make(tmp_path, running=True)
    results = asyncio.run(run(app, *[headers("wrong")] * REQUESTS_PER_MINUTE, headers("wrong"), headers(None),
                              headers(token)))
    assert [s for s, _ in results[:REQUESTS_PER_MINUTE]] == [401] * REQUESTS_PER_MINUTE
    assert [s for s, _ in results[REQUESTS_PER_MINUTE:-1]] == [429, 429]
    assert results[-1] == (200, {"ok": True, "running": True})  # the real phone still gets through
    assert launcher.calls == 0


def test_a_paired_phone_is_capped_too(tmp_path):
    token = paired_token(tmp_path / "phones.json")
    app, _, _ = make(tmp_path, running=True)
    results = asyncio.run(run(app, *[headers(token)] * (REQUESTS_PER_MINUTE + 1)))
    assert [s for s, _ in results] == [200] * REQUESTS_PER_MINUTE + [429]


def test_a_failed_launch_says_so_and_can_be_tried_again(tmp_path):
    token = paired_token(tmp_path / "phones.json")
    launcher = Launcher(fail=True)
    app, _, _ = make(tmp_path, launcher=launcher)
    results = asyncio.run(run(app, headers(token), headers(token)))
    assert [s for s, _ in results] == [500, 500]  # no "starting" after a start that never happened
    assert results[0][1]["ok"] is False and launcher.calls == 2


def test_only_post_to_the_one_route_works(tmp_path):
    token = paired_token(tmp_path / "phones.json")
    app, launcher, _ = make(tmp_path)

    async def go():
        async with TestClient(TestServer(app)) as client:
            get = await client.get("/api/start", headers=headers(token))
            other = await client.post("/api/run", headers=headers(token))
            return get.status, other.status

    assert asyncio.run(go()) == (405, 404)
    assert launcher.calls == 0


def make_with_status(tmp_path, running: bool = False, process: bool = False, clock: Clock | None = None):
    state = {"running": running, "process": process}

    async def is_running() -> bool:
        return state["running"]

    async def is_starting() -> bool:
        return state["process"]

    launcher = Launcher()
    app = create_starter_app(launcher, is_running, phones_file=tmp_path / "phones.json", clock=clock or Clock(),
                             is_starting=is_starting)
    return app, launcher, state


async def get_status(client, token):
    response = await client.get("/api/status", headers=headers(token))
    body = await response.json() if response.content_type == "application/json" else None
    return response.status, body


@pytest.mark.parametrize("running, process, expected", [
    (True, False, "running"),
    (True, True, "running"),  # the port is up: running, whatever processes there are
    (False, True, "starting"),  # `python -m arvex` is loading, opened at the PC
    (False, False, "closed"),
])
def test_status_tells_closed_starting_and_running(tmp_path, running, process, expected):
    token = paired_token(tmp_path / "phones.json")
    app, launcher, _ = make_with_status(tmp_path, running=running, process=process)

    async def go():
        async with TestClient(TestServer(app)) as client:
            return await get_status(client, token)

    # The old fields as they were, plus the starter's code version (#1968; None when the app wasn't given one).
    assert asyncio.run(go()) == (200, {"ok": True, "status": expected, "version": None})
    assert launcher.calls == 0  # asking never starts anything


def test_status_says_starting_for_two_minutes_after_the_phone_started_it(tmp_path):
    token = paired_token(tmp_path / "phones.json")
    clock = Clock()
    app, launcher, _ = make_with_status(tmp_path, clock=clock)

    async def go():
        async with TestClient(TestServer(app)) as client:
            before = await get_status(client, token)
            await client.post("/api/start", headers=headers(token))
            clock.now += START_GAP - 1
            during = await get_status(client, token)
            clock.now += 2
            after = await get_status(client, token)
            return before, during, after

    before, during, after = asyncio.run(go())
    assert before[1]["status"] == "closed" and during[1]["status"] == "starting" and after[1]["status"] == "closed"
    assert launcher.calls == 1


@pytest.mark.parametrize("token", [None, "not-a-paired-token"])
def test_status_needs_a_paired_token_and_says_nothing_else(tmp_path, token):
    paired_token(tmp_path / "phones.json")
    app, _, _ = make_with_status(tmp_path, process=True)

    async def go():
        async with TestClient(TestServer(app)) as client:
            return await get_status(client, token)

    status, body = asyncio.run(go())
    assert status == 401 and "status" not in body


def test_status_checks_host_and_origin(tmp_path):
    token = paired_token(tmp_path / "phones.json")
    app, _, _ = make_with_status(tmp_path)

    async def go():
        async with TestClient(TestServer(app)) as client:
            response = await client.get("/api/status", headers=headers(token, origin="https://evil.example.com"))
            return response.status

    assert asyncio.run(go()) == 403


def test_status_polling_never_uses_up_the_starts_or_the_refused_cap(tmp_path):
    token = paired_token(tmp_path / "phones.json")
    clock = Clock()
    app, launcher, _ = make_with_status(tmp_path, clock=clock)

    async def go():
        async with TestClient(TestServer(app)) as client:
            polls = []
            for _ in range(20):  # a minute of polling every 3 s
                polls.append((await get_status(client, token))[0])
                clock.now += 3
            start = await client.post("/api/start", headers=headers(token))
            return polls, start.status

    polls, start = asyncio.run(go())
    assert polls == [200] * 20 and start == 200 and launcher.calls == 1


def test_status_shares_the_refused_cap_and_has_its_own_limit(tmp_path):
    token = paired_token(tmp_path / "phones.json")
    app, _, _ = make_with_status(tmp_path)

    async def go():
        async with TestClient(TestServer(app)) as client:
            wrong = [(await get_status(client, "wrong"))[0] for _ in range(REQUESTS_PER_MINUTE)]
            start_after = (await client.post("/api/start", headers=headers("wrong"))).status
            paired = [(await get_status(client, token))[0] for _ in range(STATUS_PER_MINUTE + 1)]
            return wrong, start_after, paired

    wrong, start_after, paired = asyncio.run(go())
    assert wrong == [401] * REQUESTS_PER_MINUTE and start_after == 429  # guessing via status counts too
    assert paired == [200] * STATUS_PER_MINUTE + [429]


def two_paired_phones(path) -> list[str]:
    devices = PhoneDevices(path)
    tokens = [devices.pair(devices.new_code(), name) for name in ("iPhone", "iPad")]
    devices.save()
    return tokens


def test_two_phones_polling_at_once_both_get_answers(tmp_path):
    phones = two_paired_phones(tmp_path / "phones.json")
    clock = Clock()
    app, _, _ = make_with_status(tmp_path, clock=clock)

    async def go():
        async with TestClient(TestServer(app)) as client:
            polls = []
            for _ in range(20):  # a minute of both phones asking every 3 s: 40 asks
                for token in phones:
                    polls.append((await get_status(client, token))[0])
                clock.now += 3
            return polls

    assert asyncio.run(go()) == [200] * 40


def test_each_phone_has_its_own_status_limit_and_it_frees_up(tmp_path):
    first, second = two_paired_phones(tmp_path / "phones.json")
    clock = Clock()
    app, _, _ = make_with_status(tmp_path, clock=clock)

    async def go():
        async with TestClient(TestServer(app)) as client:
            flood = [(await get_status(client, first))[0] for _ in range(STATUS_PER_MINUTE + 1)]
            other = (await get_status(client, second))[0]
            clock.now += 61
            later = (await get_status(client, first))[0]
            return flood, other, later

    flood, other, later = asyncio.run(go())
    assert flood == [200] * STATUS_PER_MINUTE + [429]
    assert other == 200 and later == 200  # one phone over its limit never blocks another, and its count frees up


def test_status_is_get_only(tmp_path):
    token = paired_token(tmp_path / "phones.json")
    app, launcher, _ = make_with_status(tmp_path)

    async def go():
        async with TestClient(TestServer(app)) as client:
            return (await client.post("/api/status", headers=headers(token))).status

    assert asyncio.run(go()) == 405 and launcher.calls == 0


def test_status_polls_are_folded_in_the_starter_log(tmp_path, monkeypatch):
    # A phone asks every 3 s while ARVEX is closed. An access line for each would fill the small log within
    # hours and push out the start and crash history, so repeats of one answer share a line (#1968).
    log_file = tmp_path / "logs" / "starter.log"
    monkeypatch.setattr(starter, "LOG_FILE", log_file)
    token = paired_token(tmp_path / "phones.json")
    app, _, _ = make_with_status(tmp_path)

    async def go():
        async with TestClient(TestServer(app)) as client:
            return [(await get_status(client, sent))[0] for sent in (token, token, token, "wrong")]

    root, access = logging.getLogger(), logging.getLogger("aiohttp.access")
    kept, levels = root.handlers[:], (root.level, access.level)
    root.handlers.clear()  # as in a new starter process: with pytest's handlers on, basicConfig does nothing,
    access.setLevel(logging.NOTSET)  # and tests that run main.main() quiet this logger for the whole session
    try:
        starter._log_to_file()
        answers = asyncio.run(go())
    finally:
        for handler in root.handlers:
            handler.close()
        root.handlers[:] = kept
        root.setLevel(levels[0])
        access.setLevel(levels[1])
    text = log_file.read_text(encoding="utf-8")
    assert answers == [200, 200, 200, 401]
    assert "Refused a status request" in text  # the starter's own lines still go there
    assert text.count("GET /api/status 200 closed") == 2  # the first poll, then the 2 repeats counted at cleanup
    assert "GET /api/status 200 closed x2 in the last" in text
    assert "GET /api/status 401 refused: no token" in text
    assert "aiohttp.access" not in text and token not in text


@pytest.mark.parametrize("cmdline, expected", [
    ([r"C:\ARVEX\.venv\Scripts\python.exe", "-m", "arvex"], True),  # what run.bat runs
    (["python", "-m", "arvex", "--windowed"], True),
    (["python", "-m", "arvex.__main__"], True),  # other ways to start ARVEX (#1097)
    (["python", "-m", "arvex.main"], True),
    ([r"C:\ARVEX\.venv\Scripts\ARVEX.EXE", "--no-browser"], True),  # the installed `arvex` script
    (["/home/d/.venv/bin/arvex"], True),
    (["pythonw", "-m", "arvex.starter"], False),  # the starter itself
    ([r"C:\tools\arvex-helper.exe"], False),
    (["python", "-m", "arvexx"], False),
    (["notepad.exe", "arvex"], False),
    ([], False),
])
def test_only_arvex_itself_counts_as_starting(cmdline, expected):
    assert is_arvex_command(cmdline) is expected


def test_process_check_only_reads_and_survives_errors(monkeypatch):
    psutil = pytest.importorskip("psutil")

    class Proc:
        def __init__(self, cmdline):
            self.info = {"cmdline": cmdline}

    monkeypatch.setattr(psutil, "process_iter", lambda attrs: iter([Proc(None), Proc(["python", "-m", "arvex"])]))
    assert arvex_process_running() is True
    monkeypatch.setattr(psutil, "process_iter", lambda attrs: iter([Proc(["pythonw", "-m", "arvex.starter"])]))
    assert arvex_process_running() is False

    def denied(attrs):
        raise psutil.AccessDenied()

    monkeypatch.setattr(psutil, "process_iter", denied)
    assert arvex_process_running() is False


def test_the_command_is_fixed_to_run_bat(tmp_path):
    command = run_bat_command(tmp_path)
    assert command[:2] == ["cmd.exe", "/c"] and command[2].endswith("run.bat")
    assert len(command) == 3


def test_port_open_tells_running_from_closed():
    async def go():
        server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        try:
            up = await port_open(port)
        finally:
            server.close()
            await server.wait_closed()
        return up, await port_open(port)

    assert asyncio.run(go()) == (True, False)


def test_a_starter_port_clashing_with_arvex_is_caught():
    assert clashing_port(8767, 8765, 8766) is None
    assert clashing_port(8766, 8765, 8766) == "ARVEX_PHONE_PORT"  # it would think ARVEX is always running
    assert clashing_port(8765, 8765, 8766) == "ARVEX_PORT"


def test_the_offline_copy_has_every_face_file_the_phone_draws():
    shell = (PHONE_WEB_DIR / "sw.js").read_text(encoding="utf-8")
    assert all(f'"/face/{name}"' in shell for name in FACE_FILES)


def test_the_offline_copy_has_every_file_the_page_loads():
    # phone.js needs every script before it first connects. With one missing from the copy, an app opened fresh
    # while ARVEX is closed showed neither the Start button nor "ARVEX is starting…".
    page = (PHONE_WEB_DIR / "index.html").read_text(encoding="utf-8")
    shell = re.search(r"const SHELL = \[(.*?)\];", (PHONE_WEB_DIR / "sw.js").read_text(encoding="utf-8"), re.S)[1]
    loaded = re.findall(r'(?:src|href)="(/[^"]*)"', page)
    assert "/static/phone.js" in loaded
    assert [path for path in loaded if f'"{path}"' not in shell] == []


@pytest.fixture
def popen_env(monkeypatch):
    """Collect the env each launch gives the child; start from a clean module state."""
    seen: list[dict] = []
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **kw: seen.append(kw["env"]))
    monkeypatch.setattr(starter, "_windows_env", None)
    monkeypatch.delenv("ARVEX_WHISPER_MODEL", raising=False)
    monkeypatch.delenv("ARVEX_STARTER_PORT", raising=False)
    return seen


def test_child_reads_env_file_changed_after_the_starter_started(tmp_path, monkeypatch, popen_env):
    env_file = tmp_path / ".env"
    # popen_env's monkeypatch.delenv registered both names, so pytest restores os.environ
    # after load_starter_env writes them; nothing leaks into other tests.
    env_file.write_text("ARVEX_WHISPER_MODEL=base.en\nARVEX_STARTER_PORT=8999\n")
    starter.load_starter_env(env_file)
    assert os.environ["ARVEX_STARTER_PORT"] == "8999"  # the starter still reads its own settings
    env_file.write_text("ARVEX_WHISPER_MODEL=small.en\nARVEX_STARTER_PORT=8999\n")
    starter.launch_arvex(tmp_path)
    child = popen_env[0]
    assert "ARVEX_WHISPER_MODEL" not in child and "ARVEX_STARTER_PORT" not in child
    monkeypatch.setattr(os, "environ", child)  # what the child's own load_env_file then sees
    load_env_file(env_file)
    assert child["ARVEX_WHISPER_MODEL"] == "small.en"


def test_variables_set_in_windows_still_reach_the_child(tmp_path, monkeypatch, popen_env):
    monkeypatch.setenv("ARVEX_WHISPER_MODEL", "tiny.en")
    env_file = tmp_path / ".env"
    env_file.write_text("ARVEX_WHISPER_MODEL=base.en\n")
    starter.load_starter_env(env_file)
    starter.launch_arvex(tmp_path)
    assert popen_env[0]["ARVEX_WHISPER_MODEL"] == "tiny.en"


def test_lifeguard_restart_uses_the_same_cleaned_launch(tmp_path, monkeypatch, popen_env):
    env_file = tmp_path / ".env"
    env_file.write_text("ARVEX_WHISPER_MODEL=base.en\n")
    starter.load_starter_env(env_file)
    launches = []

    async def fake_watch(guard, is_running, last_exit, launch, push, **kw):
        launches.append(launch)

    monkeypatch.setattr(starter.lifeguard, "watch", fake_watch)

    async def not_running() -> bool:
        return False

    async def go():
        app = create_starter_app(lambda: None, not_running)
        add_watchers(app, not_running, autopilot=True)
        await app.on_startup[-1](app)
        await app["lifeguard"]

    asyncio.run(go())
    assert launches == [starter.launch_arvex]
    launches[0](tmp_path)
    assert "ARVEX_WHISPER_MODEL" not in popen_env[0]


# ---------------------------------------------------------------- #1579: the down-watch and the phone address /

def _start_watchers(monkeypatch, autopilot: bool, topic: str = ""):
    seen = []

    async def fake_watch(guard, is_running, last_exit, launch, push, **kw):
        seen.append({"guard": guard, **kw})

    monkeypatch.setattr(starter.lifeguard, "watch", fake_watch)
    monkeypatch.setenv("ARVEX_NTFY_TOPIC", topic)

    async def not_running() -> bool:
        return False

    async def go():
        app = create_starter_app(lambda: None, not_running)
        add_watchers(app, not_running, autopilot=autopilot)
        await app.on_startup[-1](app)
        await app["lifeguard"]
        await app.on_cleanup[-1](app)

    asyncio.run(go())
    return seen


@pytest.mark.parametrize("autopilot", [True, False])
def test_the_down_watch_runs_whether_the_autopilot_is_on_or_off(monkeypatch, autopilot):
    [args] = _start_watchers(monkeypatch, autopilot)
    assert isinstance(args["down"], starter.lifeguard.DownWatch)
    assert (args["guard"] is not None) is autopilot  # the lifeguard only restarts with the autopilot on


def _close_with_lifeguard(monkeypatch, watch):
    """Start the watchers with `watch` as the lifeguard, then close; returns (closed in time, the lifeguard task)."""
    monkeypatch.setattr(starter.lifeguard, "watch", watch)
    monkeypatch.setattr(starter, "STOP_WAIT", 0.05)

    async def not_running() -> bool:
        return False

    async def go():
        app = create_starter_app(lambda: None, not_running)
        add_watchers(app, not_running, autopilot=True)
        await app.on_startup[-1](app)
        await asyncio.sleep(0)
        closing = asyncio.ensure_future(app.on_cleanup[-1](app))
        done, _ = await asyncio.wait({closing}, timeout=2)  # no second cancel here, unlike wait_for
        return closing in done, app["lifeguard"]

    return asyncio.run(go())


def test_closing_never_hangs_on_a_lifeguard_that_lost_its_cancel(monkeypatch, caplog):
    # Before 3.12, asyncio.wait_for (port_open) can swallow a cancel; a handover must still end (#1968).
    async def stubborn_watch(*args, **kw):
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            pass  # the lost cancel
        await asyncio.sleep(3600)

    with caplog.at_level(logging.INFO, logger="arvex.starter"):
        closed, task = _close_with_lifeguard(monkeypatch, stubborn_watch)
    assert closed, "closing waited for the lifeguard for good"
    assert task.cancelled()  # asyncio.run's own shutdown cancels it again, and that cancel lands
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING] == [
        "The arvex-lifeguard task didn't stop within 0.05 s; closing without it"]


def test_a_lifeguard_that_failed_shows_up_in_the_log_when_the_starter_closes(monkeypatch, caplog):
    async def broken_watch(*args, **kw):
        raise RuntimeError("secret-ish detail")

    with caplog.at_level(logging.INFO, logger="arvex.starter"):
        closed, task = _close_with_lifeguard(monkeypatch, broken_watch)
    assert closed and task.done()
    messages = [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]
    assert messages == ["The arvex-lifeguard task had stopped with an error (RuntimeError)"]
    assert "secret-ish" not in caplog.text  # only the type: an error's text may carry a URL or token


def test_a_lifeguard_that_stops_when_asked_closes_without_a_word(monkeypatch, caplog):
    async def calm_watch(*args, **kw):
        await asyncio.sleep(3600)

    with caplog.at_level(logging.INFO, logger="arvex.starter"):
        closed, task = _close_with_lifeguard(monkeypatch, calm_watch)
    assert closed and task.cancelled()
    assert [r for r in caplog.records if r.levelno >= logging.WARNING] == []


def test_without_ntfy_the_starter_says_so_once_and_carries_on(monkeypatch, caplog):
    with caplog.at_level(logging.INFO, logger="arvex.starter"):
        _start_watchers(monkeypatch, autopilot=False)
    assert [r.getMessage() for r in caplog.records if "ntfy" in r.getMessage()] == [
        "ntfy isn't set up (ARVEX_NTFY_TOPIC), so no push goes out when ARVEX is down."]


def test_the_owner_check_reads_records_from_before_this_boot(monkeypatch, tmp_path):
    """#1579 Q3: a quit before the PC went off means no push the morning after."""
    [args] = _start_watchers(monkeypatch, autopilot=False)
    from arvex import lifeline

    lifeline.EXIT_FILE.write_text('{"state": "quit", "pid": -1, "at": 1}', encoding="utf-8")  # long before boot
    assert args["by_owner"]() is True


def make_page(tmp_path, phone: bool):
    async def phone_up() -> bool:
        return phone

    async def is_running() -> bool:
        return phone

    return create_starter_app(Launcher(), is_running, phones_file=tmp_path / "phones.json", phone_up=phone_up)


async def fetch(app, path, **kw):
    async with TestClient(TestServer(app)) as client:
        response = await client.get(path, headers=kw.get("headers", headers()))
        return response.status, response.headers, await response.text()


def test_with_arvex_running_slash_is_the_normal_phone_page(tmp_path):
    from arvex.phone import PAGE_POLICY

    status, h, body = asyncio.run(fetch(make_page(tmp_path, phone=True), "/"))
    # the file's bytes as served: read_text would turn a Windows checkout's CRLF into LF and fail there
    assert status == 200 and body == (PHONE_WEB_DIR / "index.html").read_bytes().decode("utf-8")
    assert h["Cache-Control"] == "no-cache" and h["Content-Security-Policy"] == PAGE_POLICY
    assert "X-Arvex-Stopped" not in h


def test_with_arvex_stopped_slash_is_the_stopped_page_not_a_bad_gateway(tmp_path):
    from arvex.phone import PAGE_POLICY

    status, h, body = asyncio.run(fetch(make_page(tmp_path, phone=False), "/"))  # no token: it carries no data
    assert status == 503 and h["X-Arvex-Stopped"] == "1"
    assert h["Cache-Control"] == "no-store" and h["Content-Security-Policy"] == PAGE_POLICY
    assert "ARVEX is stopped" in body and "Pair this phone at the PC first" in body
    assert 'src="/stopped.js"' in body and 'href="/stopped.css"' in body


def test_the_stopped_page_has_no_inline_script_or_style():
    page = (PHONE_WEB_DIR / "stopped.html").read_text(encoding="utf-8")
    assert re.findall(r"<script(?![^>]*\bsrc=)", page) == []
    assert "<style" not in page and " style=" not in page and "on" + "click=" not in page


@pytest.mark.parametrize("path, kind", [("/stopped.js", "text/javascript"), ("/stopped.css", "text/css")])
def test_the_stopped_pages_files_are_served(tmp_path, path, kind):
    status, h, body = asyncio.run(fetch(make_page(tmp_path, phone=False), path))
    assert status == 200 and h["Content-Type"].startswith(kind)
    assert body == (PHONE_WEB_DIR / path.lstrip("/")).read_bytes().decode("utf-8")  # as served, CRLF or LF


@pytest.mark.parametrize("path", ["/", "/stopped.js"])
def test_the_page_keeps_the_host_check(tmp_path, path):
    status, _h, _body = asyncio.run(fetch(make_page(tmp_path, phone=False), path,
                                          headers=headers(host="evil.example", origin=None)))
    assert status == 403


@pytest.mark.parametrize("path", ["/index.html", "/stopped.html", "/../arvex/starter.py", "/static/phone.js"])
def test_no_other_file_is_served(tmp_path, path):
    status, _h, _body = asyncio.run(fetch(make_page(tmp_path, phone=False), path))
    assert status == 404


def test_every_phone_route_goes_to_arvex_and_the_installer_maps_the_same_paths(tmp_path):
    """A new top-level phone route can't silently end up at the starter (which owns / since #1579)."""
    from arvex.hub import UIHub
    from arvex.phone import create_phone_app

    app = create_phone_app(UIHub(), PhoneDevices(tmp_path / "phones.json"))
    paths = {r.resource.canonical for r in app.router.routes()}
    assert "/" in paths
    outside = [p for p in paths - {"/"} if not any(p == m or p.startswith(m + "/") for m in PHONE_PATHS)]
    assert outside == []
    bat = (starter.PROJECT_ROOT / "scripts" / "install-starter.bat").read_text(encoding="utf-8")
    [listed] = re.findall(r'set "PHONE_PATHS=([^"]*)"', bat)
    assert tuple(listed.split()) == PHONE_PATHS
    assert "set-path / http://127.0.0.1:%STARTER_PORT%" in bat
    commands = [line for line in bat.lower().splitlines() if not line.strip().startswith("rem ")]
    assert not any("funnel" in line for line in commands)  # tailnet only


def test_the_service_worker_shows_the_stopped_page_and_never_keeps_it():
    sw = (PHONE_WEB_DIR / "sw.js").read_text(encoding="utf-8")
    assert '"X-Arvex-Stopped"' in sw
    stopped = sw.index("headers.get(STOPPED_HEADER)")
    assert stopped < sw.index("cache.put(")  # checked before anything is put in the copy
    assert '"/stopped.js"' not in sw and '"/stopped.css"' not in sw


def test_keep_running_starts_arvex_with_no_window(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setenv("ARVEX_KEEP_RUNNING", "1")
    monkeypatch.setattr(starter.subprocess, "CREATE_NO_WINDOW", 134217728, raising=False)
    monkeypatch.setattr(starter.subprocess, "Popen", lambda command, **kw: seen.update(command=command, **kw))
    starter.launch_arvex(tmp_path)
    assert seen["command"] == [str(tmp_path / ".venv" / "Scripts" / "python.exe"), "-m", "arvex"]
    assert seen["creationflags"] == 134217728


def test_a_phone_start_is_marked_unattended(popen_env):
    starter.launch_arvex()
    assert popen_env[0]["ARVEX_UNATTENDED_START"] == "1"

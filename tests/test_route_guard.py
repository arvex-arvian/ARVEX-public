"""Every route on the face server and the phone server refuses strangers (#1404).

The routes come from the apps themselves (tests/route_walk.py), so a new route is covered without
being listed here, and a new route without the guard fails these tests.
"""

import asyncio
import logging

import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from arvex import starter
from arvex.hub import UIHub
from arvex.levels import LevelFeed
from arvex.memory import MemoryStore
from arvex.phone import PhoneDevices, create_phone_app, is_allowed_host, is_allowed_phone_origin
from arvex.server import ORIGIN_EXEMPT, ORIGIN_RULES, create_app, is_allowed_levels_origin
from arvex.skills import SkillContext
from arvex.skills.phone import PhoneSkill
from arvex.starter import create_starter_app
from arvex.store import Store

from .route_walk import concrete_routes

PC_NAME = "my-pc.tail1234.ts.net"  # ARVEX_PHONE_HOST in these tests
OTHER_TAILNET = "other.tail9999.ts.net"  # someone else's Tailscale Funnel site
FOREIGN_ORIGIN = "https://evil.example"

# (method, canonical route) -> why it may answer a foreign Origin. Must equal arvex.server.ORIGIN_EXEMPT,
# so an exemption takes a visible edit in both places. Empty: every face route checks the Origin.
FACE_ORIGIN_EXEMPT: dict[tuple[str, str], str] = {}
# (method, canonical route) -> (its wider exact-match Origin rule, why). Must equal arvex.server.ORIGIN_RULES.
FACE_ORIGIN_RULES = {
    ("GET", "/levels"): (is_allowed_levels_origin, "HQ's page on this PC reads the live mic levels (#923)"),
}
HQ_ORIGIN = "http://127.0.0.1:8770"

# Phone routes that work before pairing, each with its reason. Every other route needs a device token.
PHONE_PUBLIC = {
    "/": "the app shell, which has the pairing form",
    "/manifest.webmanifest": "lets iOS add the app to the home screen before pairing",
    "/sw.js": "the offline copy of the app shell",
    "/static": "the app's own code and styles",
    "/face/{name}": "the face drawings, from a fixed list of files",
    "/api/pair": "pairing itself: the one-use code is the proof",
    "/api/rc/beat": "PRIVATE's heartbeat: its own ARVEX_RC_BEAT_TOKEN, and 404 when that isn't set",
}


@pytest.fixture
def memory(tmp_path):
    store = MemoryStore(Store(tmp_path / "arvex.db"))
    yield store
    store.close()


@pytest.fixture
def face_app(memory):
    # with memory and a levels feed, so the memory routes and /levels are registered too
    return create_app(UIHub(), memory=memory, levels=LevelFeed())


def phone_app(tmp_path, host_name: str = "") -> web.Application:
    return create_phone_app(UIHub(), PhoneDevices(tmp_path / "phones.json"), host_name=host_name)


def starter_app(tmp_path, host_name: str = "") -> web.Application:
    return create_starter_app(lambda: None, lambda: False, phones_file=tmp_path / "phones.json",
                              host_name=host_name)


async def statuses(app: web.Application, headers: dict[str, str]) -> dict[tuple[str, str], tuple[int, str]]:
    """(method, canonical) -> (status, body) for one request to every route with these headers."""
    out = {}
    async with TestClient(TestServer(app)) as client:
        for method, canonical, path in concrete_routes(app):
            response = await client.request(method, path, headers=headers)
            out[(method, canonical)] = (response.status, await response.text())
    return out


def test_the_walk_finds_every_route(face_app, tmp_path):
    face = {canonical for _method, canonical, _path in concrete_routes(face_app)}
    assert {"/", "/health", "/ws", "/audio/{clip_id}", "/api/memories", "/api/memories/{fact_id}",
            "/shop/listing/{name}", "/api/claude-code/hook", "/static", "/levels"} <= face
    phone = {canonical for _method, canonical, _path in concrete_routes(phone_app(tmp_path))}
    assert {"/api/pair", "/api/ws", "/api/ask", r"/api/shorts/{short_id}/stills/{n}", "/static"} <= phone


# --- Host: nothing answers a foreign name (DNS rebinding) ------------------------------------------

async def test_every_face_route_refuses_a_foreign_host(face_app):
    results = await statuses(face_app, {"Host": "evil.example"})
    assert results and all(status == 403 for status, _ in results.values()), results


@pytest.mark.parametrize("host", ["evil.example", f"{PC_NAME}.evil.example"])
async def test_every_phone_route_refuses_a_foreign_host(tmp_path, host):
    for app in (phone_app(tmp_path), phone_app(tmp_path, PC_NAME), starter_app(tmp_path, PC_NAME)):
        results = await statuses(app, {"Host": host})
        assert results and all(status == 403 for status, _ in results.values()), results


async def test_with_its_name_set_the_phone_server_refuses_other_tailnet_names(tmp_path):
    for app in (phone_app(tmp_path, PC_NAME), starter_app(tmp_path, PC_NAME)):
        results = await statuses(app, {"Host": OTHER_TAILNET})
        assert results and all(status == 403 for status, _ in results.values()), results


async def test_the_face_server_refuses_tailnet_names(face_app):
    results = await statuses(face_app, {"Host": PC_NAME})  # Tailscale never points at the face's port
    assert all(status == 403 for status, _ in results.values()), results


# --- Origin: no web page can drive or read ARVEX ------------------------------------------------

def test_the_origin_exemptions_are_the_ones_written_here():
    assert ORIGIN_EXEMPT == frozenset(FACE_ORIGIN_EXEMPT)
    assert ORIGIN_RULES == {key: rule for key, (rule, _why) in FACE_ORIGIN_RULES.items()}


async def test_hq_reaches_the_levels_feed_and_nothing_else(face_app):
    async with TestClient(TestServer(face_app)) as client:
        for method, canonical, path in concrete_routes(face_app):
            if (method, canonical) != ("GET", "/levels"):
                response = await client.request(method, path, headers={"Origin": HQ_ORIGIN})
                assert (response.status, await response.text()) == (403, "Origin not allowed"), canonical
        ws = await client.ws_connect("/levels", headers={"Origin": HQ_ORIGIN})  # the middleware lets HQ in
        await ws.close()


async def test_every_face_route_refuses_a_foreign_origin(face_app):
    results = await statuses(face_app, {"Origin": FOREIGN_ORIGIN})
    checked = {key: value for key, value in results.items() if key not in ORIGIN_EXEMPT}
    assert checked and all(value == (403, "Origin not allowed") for value in checked.values()), checked


@pytest.mark.parametrize("origin", ["null", "http://127.0.0.1:1", "https://127.0.0.1", f"https://{PC_NAME}"])
async def test_face_routes_refuse_near_miss_origins(face_app, origin):
    results = await statuses(face_app, {"Origin": origin})
    assert all(status == 403 for status, _ in results.values()), results


async def test_a_route_added_later_is_guarded_without_its_own_check(face_app):
    async def new_page(_request: web.Request) -> web.Response:
        return web.Response(text="private")

    face_app.router.add_get("/new", new_page)
    async with TestClient(TestServer(face_app)) as client:
        assert (await client.get("/new", headers={"Origin": FOREIGN_ORIGIN})).status == 403
        assert (await client.get("/new", headers={"Host": "evil.example"})).status == 403
        same = await client.get("/new", headers={"Origin": f"http://{client.host}:{client.port}"})
        assert same.status == 200  # the face page itself still gets through


async def test_the_face_page_still_reads_its_own_routes(face_app):
    async with TestClient(TestServer(face_app)) as client:
        own = {"Origin": f"http://{client.host}:{client.port}"}
        for path in ("/", "/health", "/static/face.js", "/api/memories"):
            assert (await client.get(path, headers=own)).status == 200, path
        assert (await client.get("/health")).status == 200  # Python callers send no Origin


async def test_a_refused_origin_logs_the_route_not_the_path(face_app, caplog):
    caplog.set_level(logging.WARNING, logger="arvex.server")
    async with TestClient(TestServer(face_app)) as client:
        await client.get("/audio/secret-clip-id", headers={"Origin": FOREIGN_ORIGIN})
    assert "/audio/{clip_id}" in caplog.text and "secret-clip-id" not in caplog.text


@pytest.mark.parametrize("origin", [FOREIGN_ORIGIN, f"https://{OTHER_TAILNET}", f"http://{PC_NAME}"])
async def test_every_phone_route_refuses_a_foreign_origin(tmp_path, origin):
    for app in (phone_app(tmp_path, PC_NAME), starter_app(tmp_path, PC_NAME)):
        results = await statuses(app, {"Origin": origin})
        assert results and all(value == (403, "Origin not allowed") for value in results.values()), results


def test_the_phone_name_pins_host_and_origin():
    assert is_allowed_host(PC_NAME, PC_NAME) and is_allowed_host(PC_NAME.upper(), PC_NAME)
    assert is_allowed_host("127.0.0.1:8766", PC_NAME) and is_allowed_host("localhost", PC_NAME)
    assert not is_allowed_host(OTHER_TAILNET, PC_NAME)
    assert is_allowed_host(OTHER_TAILNET)  # blank: any *.ts.net, as before (with a warning at start)
    assert is_allowed_phone_origin(f"https://{PC_NAME}", PC_NAME)
    assert is_allowed_phone_origin("http://127.0.0.1:8766", PC_NAME)
    assert not is_allowed_phone_origin(f"https://{OTHER_TAILNET}", PC_NAME)
    assert is_allowed_phone_origin(f"https://{OTHER_TAILNET}")


async def test_the_phone_server_still_answers_its_own_name(tmp_path):
    app = phone_app(tmp_path, PC_NAME)
    async with TestClient(TestServer(app)) as client:
        own = {"Host": PC_NAME, "Origin": f"https://{PC_NAME}"}
        assert (await client.get("/", headers=own)).status == 200
        assert (await client.get("/api/check", headers=own)).status == 401  # past the guard, to the token


@pytest.mark.parametrize(("host", "warned"), [
    ("", "is blank"),
    (f"https://{PC_NAME}/", "should be a name only"),  # would refuse every address: say so at start
    (f"{PC_NAME}:443", "should be a name only"),
    (PC_NAME, None),
])
def test_the_phone_name_is_checked_at_start(monkeypatch, tmp_path, caplog, host, warned):
    monkeypatch.setenv("ARVEX_PHONE", "on")
    monkeypatch.setenv("ARVEX_PHONE_HOST", host)
    caplog.set_level(logging.WARNING, logger="arvex.skills.phone")

    async def start() -> None:
        skill = PhoneSkill()
        skill.devices = PhoneDevices(tmp_path / "phones.json")
        monkeypatch.setattr(skill, "_serve", _no_serve)
        assert skill.setup(SkillContext(hub=UIHub())) is True
        await skill._task

    asyncio.run(start())
    warnings = [r.getMessage() for r in caplog.records if "ARVEX_PHONE_HOST" in r.getMessage()]
    if warned is None:
        assert warnings == []
    else:
        assert len(warnings) == 1 and warned in warnings[0]


@pytest.mark.parametrize(("host", "warned"), [
    ("", "is blank"),
    (f"https://{PC_NAME}/", "should be a name only"),
    (PC_NAME, None),
])
def test_the_starter_checks_the_phone_name_too(monkeypatch, caplog, host, warned):
    # The starter runs while ARVEX is closed, so ARVEX's own warning may never be logged.
    monkeypatch.setattr(starter, "load_starter_env", lambda _path: None)
    monkeypatch.setattr(starter, "_log_to_file", lambda: None)
    monkeypatch.setattr(starter.starter_serve, "run", lambda *_args, **_kwargs: 0)
    monkeypatch.setenv("ARVEX_STARTER_PORT", "8767")
    monkeypatch.setenv("ARVEX_PORT", "8765")
    monkeypatch.setenv("ARVEX_PHONE_PORT", "8766")
    monkeypatch.setenv("ARVEX_AUTOPILOT", "0")
    monkeypatch.setenv("ARVEX_PHONE_HOST", host)
    caplog.set_level(logging.WARNING, logger="arvex.starter")

    assert starter.main() == 0
    warnings = [r.getMessage() for r in caplog.records if "ARVEX_PHONE_HOST" in r.getMessage()]
    if warned is None:
        assert warnings == []
    else:
        assert len(warnings) == 1 and warned in warnings[0]


async def _no_serve(_app: web.Application, _port: int) -> None:
    return None


# --- the phone's device token ----------------------------------------------------------------------

def token_cases(devices: PhoneDevices) -> dict[str, dict[str, str]]:
    revoked = devices.pair(devices.new_code(), "old iPhone")
    devices.forget_all()
    return {"none": {}, "wrong": {"Authorization": "Bearer not-a-paired-token"},
            "revoked": {"Authorization": f"Bearer {revoked}"}}


async def test_every_phone_route_but_pairing_needs_a_device_token(tmp_path):
    devices = PhoneDevices(tmp_path / "phones.json")
    app = create_phone_app(UIHub(), devices)
    private = [(m, c, p) for m, c, p in concrete_routes(app) if c not in PHONE_PUBLIC and c != "/api/ws"]
    assert len(private) > 15
    async with TestClient(TestServer(app)) as client:
        for case, headers in token_cases(devices).items():
            for method, canonical, path in private:
                response = await client.request(method, path, headers=headers)
                assert response.status == 401, (case, method, canonical)


async def test_the_phone_socket_needs_a_device_token(tmp_path):
    devices = PhoneDevices(tmp_path / "phones.json")
    app = create_phone_app(UIHub(), devices)
    async with TestClient(TestServer(app)) as client:
        for case, headers in token_cases(devices).items():
            ws = await client.ws_connect("/api/ws")
            token = headers.get("Authorization", "")[7:]
            await ws.send_json({"type": "hello", **({"token": token} if token else {})})
            await ws.receive(timeout=2)
            assert ws.close_code == 4401, case


async def test_a_revoked_phone_is_cut_off_mid_connection(tmp_path):
    devices = PhoneDevices(tmp_path / "phones.json")
    app = create_phone_app(UIHub(), devices)
    async with TestClient(TestServer(app)) as client:
        token = devices.pair(devices.new_code(), "iPhone")
        ws = await client.ws_connect("/api/ws")
        await ws.send_json({"type": "hello", "token": token})
        assert (await ws.receive_json(timeout=2))["type"] == "state"
        devices.forget_all()
        for _ in range(20):
            message = await ws.receive(timeout=2)
            if ws.closed:
                break
        assert ws.close_code == 4401, message


async def test_pairing_only_takes_json(tmp_path):
    devices = PhoneDevices(tmp_path / "phones.json")
    app = create_phone_app(UIHub(), devices)
    async with TestClient(TestServer(app)) as client:
        code = devices.new_code()
        # A cross-site form or text/plain post needs no preflight, so it must not count as a try.
        for _ in range(10):
            response = await client.post("/api/pair", data='{"code": "WRONG123"}',
                                         headers={"Content-Type": "text/plain"})
            assert response.status == 400
        assert devices.pending is not None and devices.pending.attempts_left > 0
        good = await client.post("/api/pair", json={"code": code, "name": "iPhone"})
        assert good.status == 200 and devices.is_paired((await good.json())["token"])

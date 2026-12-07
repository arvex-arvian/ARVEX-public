"""The remote path's security guards (#19, docs/security/remote-review.md).

One file for the review's checks, so they don't fight tests/test_phone*.py: every route needs a paired token
unless it is on a short public list, "forget my phones" locks out HTTP, an open socket and the starter, only this
PC's names and origins get in, path parameters can't leave their folders, and no secret reaches a log or a reply.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import numpy as np
import pytest
from aiohttp import WSMsgType, WSServerHandshakeError, web
from aiohttp.test_utils import TestClient, TestServer
from yarl import URL

from arvex.hub import UIHub
from arvex.phone import PhoneDevices, create_phone_app, is_allowed_host, is_allowed_phone_origin
from arvex.skills import SkillContext
from arvex.skills.phone import PAIR_AT_PC, PhoneSkill, spoken_code
from arvex.starter import create_starter_app
from arvex.voiceid import SpeakerResult

TS_HOST = "pc.tail1234.ts.net"
SHORT_ID = "2026-01-01-safe"
SECRET = "outside-the-root"  # the content of a file next to the roots: never served
API_KEY = "sk-ant-test-not-a-real-key-0123456789"

# Served to anyone who reaches the PC's Tailscale name: the app shell and pairing (pairing has its own guess limit).
PUBLIC = {"/", "/manifest.webmanifest", "/sw.js", "/api/pair", "/static", "/face/{name}"}
# Checked in their own way: the socket's token is in its first message (close 4401), the laptop beat has its own.
OWN_AUTH = {"/api/ws": "hello token -> close 4401", "/api/rc/beat": "ARVEX_RC_BEAT_TOKEN -> 401, or 404 when unset"}
# The stopped page and its files are fixed static files with no data (#1579); start and status need a paired phone.
STARTER_PUBLIC = {"/", "/stopped.js", "/stopped.css"}


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class Launcher:
    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> None:
        self.calls += 1


async def never_running() -> bool:
    return False


def route_keys(app: web.Application) -> set[tuple[str, str]]:
    """(method, canonical path) for every route, HEAD included (aiohttp adds it to each GET)."""
    return {(route.method, route.resource.canonical) for route in app.router.routes() if route.resource is not None}


def fill(canonical: str) -> str:
    """A path to call: each {id} part becomes "x", the still number "1"."""
    return canonical.replace("{n}", "1").replace("{clip_id}", "x").replace("{shot_id}", "x") \
        .replace("{short_id}", SHORT_ID).replace("{long_id}", SHORT_ID).replace("{name}", "face.js")


def make_short(root: Path, name: str = SHORT_ID) -> Path:
    folder = root / name
    (folder / "storyboard").mkdir(parents=True)
    (folder / "script.json").write_text("{}", encoding="utf-8")
    return folder


@pytest.fixture
def roots(tmp_path):
    (tmp_path / "secret.txt").write_text(SECRET, encoding="utf-8")
    shorts, longs = tmp_path / "shorts", tmp_path / "long"
    make_short(shorts)
    make_short(longs)
    return shorts, longs


@pytest.fixture
def devices(tmp_path):
    return PhoneDevices(tmp_path / "phones.json", clock=Clock())


def phone_app(devices: PhoneDevices, roots, hub: UIHub | None = None, **kw) -> web.Application:
    shorts, longs = roots

    async def transcribe(_audio):
        return "ARVEX what's the time"

    async def dashboard():
        return {"ok": True, "cpu": 3}

    return create_phone_app(hub or UIHub(), devices, host_name=kw.pop("host_name", ""),
                            transcribe=lambda: transcribe, decoder=lambda _data: np.zeros(1600, np.float32),
                            dashboard=dashboard, shorts_root=shorts, long_root=longs, **kw)


def revoked_token(devices: PhoneDevices) -> str:
    """A token that was paired, then taken back by "forget my phones"."""
    token = devices.pair(devices.new_code(), "Lost iPhone")
    assert token
    devices.forget_all()
    return token


async def call(client: TestClient, method: str, path: str, token: str | None) -> int:
    headers = {"Authorization": f"Bearer {token}"} if token is not None else {}
    body = {"json": {}} if method in {"POST", "PUT", "PATCH", "DELETE"} else {}
    async with client.request(method, path, headers=headers, **body) as response:
        return response.status


# --- every route needs a token (the route-table guard) ----------------------------------------------------------


async def open_routes(app: web.Application, devices: PhoneDevices) -> list[str]:
    """Every route outside PUBLIC and OWN_AUTH that answers anything but 401 or 403 without a good token.

    Never 404, 400 or 200: the token is checked before anything else, so nothing leaks about which ids exist."""
    revoked = revoked_token(devices)
    guarded = sorted(k for k in route_keys(app) if k[1] not in PUBLIC and k[1] not in OWN_AUTH)
    assert len(guarded) >= 25  # the walk really covers the API, not an empty list
    found = []
    async with TestClient(TestServer(app)) as client:
        for method, canonical in guarded:
            for token in (None, "wrong", revoked):
                status = await call(client, method, fill(canonical), token)
                if status not in (401, 403):
                    found.append(f"{method} {canonical} ({'none' if token is None else 'bad'} token): {status}")
    return found


async def test_every_phone_route_refuses_a_missing_wrong_or_revoked_token(devices, roots):
    assert await open_routes(phone_app(devices, roots), devices) == []


def test_every_route_is_in_exactly_one_list(devices, roots):
    paths = {canonical for _method, canonical in route_keys(phone_app(devices, roots))}
    assert PUBLIC <= paths, f"gone from the app, take them off PUBLIC: {PUBLIC - paths}"
    assert set(OWN_AUTH) <= paths, f"gone from the app, take them off OWN_AUTH: {set(OWN_AUTH) - paths}"
    assert not PUBLIC & set(OWN_AUTH)


async def test_a_new_route_without_a_token_check_is_caught(devices, roots):
    """The guard above would fail for a route someone adds later and forgets to protect."""
    app = phone_app(devices, roots)

    async def open_door(_request: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    app.router.add_get("/api/new-thing", open_door)
    found = await open_routes(app, devices)
    assert found and all("/api/new-thing" in line for line in found)
    assert {line.split()[0] for line in found} == {"GET", "HEAD"}


async def test_the_public_routes_hand_out_nothing_private(devices, roots):
    async with TestClient(TestServer(phone_app(devices, roots))) as client:
        for path in ("/", "/manifest.webmanifest", "/sw.js", "/face/face.js"):
            assert (await client.get(path)).status == 200
        assert (await client.get("/face/config.py")).status == 404  # the fixed face list only
        assert (await client.get("/static/../../arvex/config.py")).status in (403, 404)
        pair = await client.post("/api/pair", json={"code": "WRONG123"})
        assert pair.status == 403 and "token" not in await pair.json()
        # No CORS: a cross-site JSON post's preflight fails, so another site can't spend the pairing code (M1).
        preflight = await client.options("/api/pair", headers={"Access-Control-Request-Method": "POST"})
        assert preflight.status == 405 and "Access-Control-Allow-Origin" not in preflight.headers


async def test_every_starter_route_refuses_a_missing_wrong_or_revoked_token(tmp_path):
    phones = tmp_path / "phones.json"
    devices = PhoneDevices(phones)
    revoked = devices.pair(devices.new_code(), "Lost iPhone")
    devices.forget_all()
    devices.save()
    launch = Launcher()
    app = create_starter_app(launch, never_running, phones_file=phones, clock=Clock())
    guarded = sorted(k for k in route_keys(app) if k[1] not in STARTER_PUBLIC)
    assert {path for _m, path in guarded} == {"/api/start", "/api/status"}
    async with TestClient(TestServer(app)) as client:
        for method, path in guarded:
            for token in (None, "wrong", revoked):
                assert await call(client, method, path, token) in (401, 403), f"{method} {path}"
    assert launch.calls == 0


# --- "forget my phones" locks out everything at once ------------------------------------------------------------


async def test_forget_my_phones_locks_out_http_the_open_socket_and_the_starter(tmp_path, roots):
    devices = PhoneDevices(tmp_path / "phones.json", clock=Clock())
    token = devices.pair(devices.new_code(), "iPhone")
    devices.save()
    launch = Launcher()
    starter = create_starter_app(launch, never_running, phones_file=devices.path, clock=Clock())
    auth = {"Authorization": f"Bearer {token}"}
    async with TestClient(TestServer(phone_app(devices, roots))) as phone, \
            TestClient(TestServer(starter)) as start:
        assert (await phone.get("/api/check", headers=auth)).status == 200
        assert (await start.get("/api/status", headers=auth)).status == 200
        ws = await phone.ws_connect("/api/ws")
        await ws.send_json({"type": "hello", "token": token})
        assert (await ws.receive_json(timeout=2))["type"] == "state"

        # The real voice path: PhoneSkill.run("forget") does exactly these two steps.
        devices.forget_all()
        devices.save()

        closed = await ws.receive(timeout=2)
        assert closed.type in (WSMsgType.CLOSE, WSMsgType.CLOSED) and ws.close_code == 4401
        assert (await phone.get("/api/check", headers=auth)).status == 401
        assert (await start.post("/api/start", headers=auth)).status == 401
        again = await phone.ws_connect("/api/ws")
        await again.send_json({"type": "hello", "token": token})
        await again.receive(timeout=2)
        assert again.close_code == 4401
    assert launch.calls == 0


# --- Host and Origin -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("host", "extra", "ok"), [
    ("127.0.0.1:8766", "", True),
    ("localhost", TS_HOST, True),
    (TS_HOST, TS_HOST, True),
    (TS_HOST.upper(), TS_HOST, True),
    ("other.tail1234.ts.net", TS_HOST, False),  # someone else's Funnel site is also on *.ts.net
    ("evil.example.com", "", False),
    ("evil.example.com", TS_HOST, False),
    ("127.0.0.1.evil.com", "", False),
    ("", "", False),
    (None, TS_HOST, False),
])
def test_only_this_pcs_names_are_allowed(host, extra, ok):
    assert is_allowed_host(host, extra) is ok


@pytest.mark.parametrize(("origin", "extra", "ok"), [
    (None, TS_HOST, True),  # not a browser (curl, a Shortcut): the token decides
    (f"https://{TS_HOST}", TS_HOST, True),
    (f"http://{TS_HOST}", TS_HOST, False),  # Tailscale serve is HTTPS only
    ("https://other.tail1234.ts.net", TS_HOST, False),
    ("https://evil.example.com", TS_HOST, False),
    ("http://127.0.0.1:8766", TS_HOST, True),
    ("null", TS_HOST, False),
])
def test_only_this_pcs_origins_are_allowed(origin, extra, ok):
    assert is_allowed_phone_origin(origin, extra) is ok


async def test_with_the_phone_host_set_both_servers_refuse_other_names_and_origins(devices, roots, tmp_path):
    token = devices.pair(devices.new_code(), "iPhone")
    devices.save()
    auth = {"Authorization": f"Bearer {token}"}
    starter = create_starter_app(Launcher(), never_running, phones_file=devices.path, host_name=TS_HOST,
                                 clock=Clock())
    async with TestClient(TestServer(phone_app(devices, roots, host_name=TS_HOST))) as phone, \
            TestClient(TestServer(starter)) as start:
        own = {"Host": TS_HOST, "Origin": f"https://{TS_HOST}"}
        assert (await phone.get("/api/check", headers={**auth, **own})).status == 200
        assert (await start.get("/api/status", headers={**auth, **own})).status == 200
        for bad in ({"Host": "other.tail1234.ts.net"}, {"Host": "evil.example.com"},
                    {"Host": TS_HOST, "Origin": "https://other.tail1234.ts.net"},
                    {"Host": TS_HOST, "Origin": "https://evil.example.com"}):
            assert (await phone.get("/api/check", headers={**auth, **bad})).status == 403, bad
            assert (await phone.post("/api/ask", json={"text": "hi"}, headers={**auth, **bad})).status == 403, bad
            assert (await start.post("/api/start", headers={**auth, **bad})).status == 403, bad
        with pytest.raises(WSServerHandshakeError) as refused:  # refused before a hello is read
            await phone.ws_connect("/api/ws", headers={"Host": TS_HOST, "Origin": "https://evil.example.com"})
        assert refused.value.status == 403
        with pytest.raises(WSServerHandshakeError):
            await phone.ws_connect("/api/ws", headers={"Host": "other.tail1234.ts.net"})


# --- path parameters stay in their folders ---------------------------------------------------------------------

ESCAPES = ["..", "%2e%2e", "..%2fsecret.txt", "..%5csecret.txt", "C:%5cWindows", "%2fetc%2fpasswd",
           "2026-01-01-safe%2f..%2f..%2fsecret.txt", "2026-01-01-safe%00"]


@pytest.mark.parametrize("bad", ESCAPES)
async def test_short_and_long_ids_cannot_leave_their_folders(devices, roots, bad):
    token = devices.pair(devices.new_code(), "iPhone")
    auth = {"Authorization": f"Bearer {token}"}
    async with TestClient(TestServer(phone_app(devices, roots))) as client:
        for good in (f"/api/shorts/{SHORT_ID}", f"/api/long/{SHORT_ID}"):  # the roots are really there
            assert (await client.get(good, headers=auth)).status == 200
        for template in ("/api/shorts/{}", "/api/shorts/{}/video", "/api/shorts/{}/stills/1",
                         "/api/long/{}", "/api/long/{}/video"):
            response = await client.get(URL(template.format(bad), encoded=True), headers=auth)
            assert response.status == 404, template.format(bad)
            assert SECRET not in await response.text()
        for template in ("/api/shorts/{}/choice", "/api/shorts/{}/changes", "/api/shorts/{}/storyboard/ok"):
            response = await client.post(URL(template.format(bad), encoded=True), json={}, headers=auth)
            assert response.status == 404, template.format(bad)


async def test_a_symlinked_short_folder_is_refused(devices, roots, tmp_path):
    shorts, _longs = roots
    outside = make_short(tmp_path / "elsewhere")
    try:
        (shorts / "2026-02-02-link").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("symlinks need a privilege on this Windows account")
    token = devices.pair(devices.new_code(), "iPhone")
    auth = {"Authorization": f"Bearer {token}"}
    async with TestClient(TestServer(phone_app(devices, roots))) as client:
        assert (await client.get(f"/api/shorts/{SHORT_ID}", headers=auth)).status == 200
        assert (await client.get("/api/shorts/2026-02-02-link", headers=auth)).status == 404


async def test_ids_that_are_lookups_and_still_numbers_give_nothing_away(devices, roots):
    token = devices.pair(devices.new_code(), "iPhone")
    auth = {"Authorization": f"Bearer {token}"}
    async with TestClient(TestServer(phone_app(devices, roots))) as client:
        for path in ("/api/audio/..%2fsecret.txt", "/api/quick/shot/..%2fsecret.txt",
                     f"/api/shorts/{SHORT_ID}/stills/..", f"/api/shorts/{SHORT_ID}/stills/%2e%2e",
                     f"/api/shorts/{SHORT_ID}/stills/100"):
            response = await client.get(URL(path, encoded=True), headers=auth)
            assert response.status in (404, 503), path  # 503: quick actions off in this app
            assert SECRET not in await response.text()


# --- nothing secret in logs or replies -------------------------------------------------------------------------


async def test_no_token_code_or_api_key_reaches_a_log_or_a_reply(devices, roots, caplog, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", API_KEY)
    caplog.set_level(logging.DEBUG)
    hub = UIHub()

    async def answer(message: dict) -> None:  # the assistant's side of /api/ask, without Claude
        if message.get("turn"):
            hub.turns.finish(message["turn"], "It's noon.")

    hub.on_message(answer)
    replies: list[str] = []
    statuses: list[int] = []
    async with TestClient(TestServer(phone_app(devices, roots, hub=hub))) as client:
        code = devices.new_code()
        wrong = await client.post("/api/pair", json={"code": "WRONG123", "name": "x"})
        replies.append(await wrong.text())
        paired = await client.post("/api/pair", json={"code": code, "name": "iPhone"})
        token = (await paired.json())["token"]  # the one reply that carries the token
        auth = {"Authorization": f"Bearer {token}"}
        for method, path, kw in (("GET", "/api/check", {}), ("GET", "/api/dashboard", {}),
                                 ("POST", "/api/ask", {"json": {"text": "What's the time?"}}),
                                 ("POST", "/api/voice", {"data": b"m4a"}),
                                 ("POST", "/api/voice?listen=wake", {"data": b"m4a"}),
                                 ("GET", "/api/check", {"headers": {"Authorization": f"Bearer {token}x"}})):
            async with client.request(method, path, headers=kw.pop("headers", auth), **kw) as response:
                replies.append(await response.text())
                statuses.append(response.status)
        assert statuses == [200, 200, 200, 200, 200, 401]  # each route really ran, the last with a wrong token
        ws = await client.ws_connect("/api/ws")
        await ws.send_json({"type": "hello", "token": token})
        replies.append(str(await ws.receive_json(timeout=2)))
        devices.forget_all()
        await ws.receive(timeout=2)
        await asyncio.sleep(0)
    logged = "\n".join(f"{r.getMessage()} {r.exc_text or ''}" for r in caplog.records)
    assert "Paired a phone" in logged  # the logs were really captured
    for secret in (token, code, API_KEY):
        assert secret not in logged
        assert not any(secret in reply for reply in replies)


# The Shortcut install recipe holding no token is tests/test_shortcut_recipe.py's job.


async def test_a_phone_never_gets_a_pairing_code(tmp_path):
    """With voice lock off, a phone's "pair my phone" still runs the skill: it must not hand out a code (L1)."""
    skill = PhoneSkill()
    skill.devices, skill.ready = PhoneDevices(tmp_path / "phones.json"), True
    assert skill.needs_speaker  # so the assistant passes the turn's trigger in ctx.speaker
    said = await skill.run(SkillContext(speaker=SpeakerResult("unknown", "remote", None, "voice_lock_off")), "pair")
    assert said == PAIR_AT_PC and skill.devices.pending is None


async def test_a_phone_never_gets_a_pairing_code_through_the_assistant_with_voice_lock_off(tmp_path):
    """The assistant must pass the turn's trigger to the skill even with no speaker check, or L1 reopens."""
    from arvex.assistant import Assistant, Event

    from .fakes import FakeBrain, FakeSynth, RecordingHub

    skill = PhoneSkill()
    skill.devices, skill.ready = PhoneDevices(tmp_path / "phones.json"), True
    synth = FakeSynth()
    assistant = Assistant(RecordingHub(), FakeBrain("Chat reply."), synth, follow_up_seconds=0,
                          skills=[skill], skill_context=SkillContext())
    await assistant._handle(Event("ask", "pair my phone", trigger="remote"))
    assert " ".join(synth.texts) == PAIR_AT_PC and skill.devices.pending is None
    await assistant._handle(Event("ask", "pair my phone", trigger="typed"))
    assert skill.devices.pending is not None


@pytest.mark.parametrize("trigger", ["wake", "hotkey", "typed"])
async def test_the_pc_still_gets_its_pairing_code(tmp_path, trigger):
    skill = PhoneSkill()
    skill.devices, skill.ready = PhoneDevices(tmp_path / "phones.json"), True
    said = await skill.run(SkillContext(speaker=SpeakerResult("unknown", trigger, None, "voice_lock_off")), "pair")
    assert skill.devices.pending is not None and spoken_code(skill.devices.pending.code) in said


async def test_a_phone_may_still_forget_every_phone(tmp_path):
    """A lost phone's owner can lock everything from another paired phone: locking out is always allowed."""
    skill = PhoneSkill()
    skill.devices = PhoneDevices(tmp_path / "phones.json")
    token = skill.devices.pair(skill.devices.new_code(), "iPhone")
    said = await skill.run(SkillContext(speaker=SpeakerResult("unknown", "remote", None, "no_audio")), "forget")
    assert said == "Done. I've unpaired your phone." and not skill.devices.is_paired(token)


# --- uploaded phone audio --------------------------------------------------------------------------------------


async def test_a_phone_recording_over_the_size_limit_is_refused_unread(devices, roots):
    from arvex.phone import MAX_VOICE_BYTES

    heard: list[int] = []

    async def transcribe(audio):
        heard.append(audio.size)
        return "ARVEX hello"

    token = devices.pair(devices.new_code(), "iPhone")
    app = create_phone_app(UIHub(), devices, transcribe=lambda: transcribe,
                           decoder=lambda _d: np.zeros(1600, np.float32))
    async with TestClient(TestServer(app)) as client:
        response = await client.post("/api/voice", data=b"x" * (MAX_VOICE_BYTES + 1),
                                     headers={"Authorization": f"Bearer {token}"})
        assert response.status == 413
    assert heard == []

import asyncio
import json
import logging

import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex import glitches
from arvex.hub import UIHub
from arvex.notify.webpush import STORE
from arvex.phone import (
    CODE_ATTEMPTS,
    CODE_LENGTH,
    CODE_SECONDS,
    PHONE_WEB_DIR,
    VOICE_SECONDS,
    PhoneDevices,
    _disconnect_reason,
    create_phone_app,
    is_allowed_host,
    is_allowed_phone_origin,
)
from arvex.skills import SkillContext
from arvex.skills.phone import PhoneSkill, spoken_code


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def devices(tmp_path):
    return PhoneDevices(tmp_path / "phones.json", clock=Clock())


# --- pairing ------------------------------------------------------------------------

def test_a_code_pairs_once_and_only_the_hash_is_kept(devices):
    code = devices.new_code()
    assert len(code) == CODE_LENGTH
    token = devices.pair(code.lower()[:4] + " " + code.lower()[4:], "Dilshan's iPhone")  # typed loosely
    assert token and devices.is_paired(token)
    assert devices.pair(code, "again") is None  # one use only
    devices.save()
    saved = devices.path.read_text()
    assert token not in saved and "token_sha256" in saved

    reloaded = PhoneDevices(devices.path)
    reloaded.load()
    assert reloaded.is_paired(token)
    assert not reloaded.is_paired("someone-else")
    assert not reloaded.is_paired(None)


def test_wrong_codes_use_up_the_code(devices):
    code = devices.new_code()
    for _ in range(CODE_ATTEMPTS):
        assert devices.pair("WRONG123", "x") is None
    assert devices.pair(code, "x") is None  # too many tries: ask for a new one


def test_a_code_expires(devices):
    code = devices.new_code()
    devices.clock.now += CODE_SECONDS + 1
    assert devices.pair(code, "x") is None


def test_no_more_than_ten_phones(devices):
    for _ in range(10):
        assert devices.pair(devices.new_code(), "x")
    assert devices.full
    assert devices.pair(devices.new_code(), "x") is None  # refused, never drops an older phone
    assert len(devices.phones) == 10


def test_forget_all_unpairs_every_phone(devices):
    token = devices.pair(devices.new_code(), "x")
    assert devices.forget_all() == 1
    assert not devices.is_paired(token)


def test_a_broken_phones_file_means_no_phones(devices):
    devices.path.write_text("not json")
    devices.load()
    assert devices.phones == []


def test_hosts_and_origins():
    assert is_allowed_host("127.0.0.1:8766")
    assert is_allowed_host("my-pc.tail1234.ts.net")
    assert is_allowed_host("pc.example.lan", extra="pc.example.lan")
    assert not is_allowed_host("evil.example.com")
    assert not is_allowed_host("ts.net.evil.com")
    assert not is_allowed_host(None)
    assert is_allowed_phone_origin(None)
    assert is_allowed_phone_origin("https://my-pc.tail1234.ts.net")
    assert is_allowed_phone_origin("http://127.0.0.1:8766")
    assert not is_allowed_phone_origin("http://my-pc.tail1234.ts.net")  # Tailscale is always HTTPS
    assert not is_allowed_phone_origin("https://evil.example.com")


# --- the server -----------------------------------------------------------------------

@pytest.fixture
async def phone(devices):
    hub = UIHub()
    received = []
    hub.on_message(received.append)
    async with TestClient(TestServer(create_phone_app(hub, devices, face="hologram"))) as client:
        client.hub, client.devices, client.received = hub, devices, received
        yield client


class PCFace:
    async def send_json(self, message: dict) -> None:
        pass


async def paired_socket(client):
    token = client.devices.pair(client.devices.new_code(), "iPhone")
    ws = await client.ws_connect("/api/ws")
    await ws.send_json({"type": "hello", "token": token})
    hello = await ws.receive_json(timeout=2)
    return ws, token, hello


@pytest.mark.parametrize(("seconds", "sent"), [(4, 4.0), (0, 0.0), (-3, 0.0)])
async def test_a_phone_learns_how_long_to_listen_for_a_follow_up(devices, seconds, sent):
    # Hands-free on the phone listens for a follow-up as long as the PC does (#1970); 0 turns it off.
    app = create_phone_app(UIHub(), devices, follow_up_seconds=seconds)
    async with TestClient(TestServer(app)) as client:
        client.devices = devices
        ws, _token, hello = await paired_socket(client)
        assert hello["follow_up"] == sent
        await ws.close()


def test_hands_free_on_the_phone_stays_as_switched():
    # #1970: on unless switched off (as before), remembered per phone, the screen kept on, the iPhone limit said.
    page = (PHONE_WEB_DIR / "index.html").read_text(encoding="utf-8")
    hands_free = (PHONE_WEB_DIR / "phone-handsfree.js").read_text(encoding="utf-8")
    assert 'id="listen" class="chip" type="button" aria-pressed="false"' in page
    assert "Works only while ARVEX is open on screen." in page
    assert 'store.get(LISTEN_KEY) !== "off"' in hands_free
    assert 'navigator.wakeLock.request("screen")' in hands_free  # driven in tests/test_phone_handsfree_js.py


async def test_the_page_and_manifest_need_no_token(phone):
    page = await phone.get("/")
    assert page.status == 200
    assert "Pair this phone" in await page.text()
    assert "default-src 'self'" in page.headers["Content-Security-Policy"]
    manifest = await phone.get("/manifest.webmanifest")
    assert json.loads(await manifest.text())["display"] == "fullscreen"
    assert (await phone.get("/face/face.js")).status == 200  # the PC's face, drawn on the phone


async def test_the_offline_copy_keeps_only_the_apps_own_files(phone):
    worker = await phone.get("/sw.js")  # at the root, so it can keep "/" for when ARVEX is closed
    assert worker.status == 200 and "javascript" in worker.headers["Content-Type"]
    text = await worker.text()
    assert '"/static/phone.js"' in text and "/api/" not in text  # never the API, voice or audio


async def test_api_needs_a_paired_token(phone):
    assert (await phone.get("/api/check")).status == 401
    assert (await phone.get("/api/check", headers={"Authorization": "Bearer nope"})).status == 401
    token = phone.devices.pair(phone.devices.new_code(), "iPhone")
    ok = await phone.get("/api/check", headers={"Authorization": f"Bearer {token}"})
    assert (await ok.json())["ok"] is True


async def test_pairing_over_http(phone):
    bad = await phone.post("/api/pair", json={"code": "WRONG123"})
    assert bad.status == 403
    code = phone.devices.new_code()
    good = await phone.post("/api/pair", json={"code": code, "name": "iPhone"})
    token = (await good.json())["token"]
    assert phone.devices.is_paired(token)
    assert phone.devices.path.exists()
    assert (await phone.post("/api/pair", data="nope")).status == 400


async def test_a_stranger_host_or_origin_is_refused(phone):
    assert (await phone.get("/", headers={"Host": "evil.example.com"})).status == 403
    stranger = {"Origin": "https://evil.example.com"}
    assert (await phone.post("/api/pair", json={"code": "x"}, headers=stranger)).status == 403


async def test_a_socket_without_a_good_token_is_closed(phone):
    ws = await phone.ws_connect("/api/ws")
    await ws.send_json({"type": "hello", "token": "guess"})
    msg = await ws.receive(timeout=2)
    assert ws.closed or msg.type.name in {"CLOSE", "CLOSED"}
    assert ws.close_code == 4401
    assert phone.received == []


async def test_a_paired_phone_sees_the_face_and_can_talk(phone):
    ws, token, hello = await paired_socket(phone)
    # follow_up: ARVEX_FOLLOW_UP_SECONDS, how long a hands-free phone listens after a reply (#1970)
    assert hello == {"type": "state", "state": "idle", "detail": "", "paused": False, "face": "hologram",
                     "follow_up": 6.0}
    assert not phone.hub.has_clients  # a phone never counts as the PC's face

    await phone.hub.broadcast({"type": "sand", "to": 1})  # stays on the PC
    await phone.hub.send_transcript("assistant", "Good evening.")
    msg = await ws.receive_json(timeout=2)
    assert msg == {"type": "transcript", "role": "assistant", "text": "Good evening.", "final": True}

    await ws.send_json({"type": "ask", "text": "What's the time?", "extra": "dropped"})
    await ws.send_json({"type": "played", "id": "x"})  # only the PC's face reports playback
    await ws.send_json({"type": "face_shown", "face": "x"})
    await ws.send_json({"type": "resume"})  # only the PC undoes the kill switch
    await ws.send_json({"type": "stop_all"})
    for _ in range(100):
        if len(phone.received) >= 2:
            break
        await asyncio.sleep(0.01)
    assert phone.received == [{"type": "ask", "text": "What's the time?", "remote": True}, {"type": "stop_all"}]
    await ws.close()


async def test_forgetting_phones_cuts_off_an_open_app(phone):
    ws, token, _ = await paired_socket(phone)
    phone.devices.forget_all()
    msg = await ws.receive(timeout=2)
    assert msg.type.name in {"CLOSE", "CLOSED"} and ws.close_code == 4401
    assert (await phone.get("/api/check", headers={"Authorization": f"Bearer {token}"})).status == 401


async def disconnect_lines(caplog):
    for _ in range(200):
        lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Phone disconnected")]
        if lines:
            return lines
        await asyncio.sleep(0.01)
    return []


@pytest.mark.parametrize("unpair, line", [
    (False, "Phone disconnected: code 1000, client closed (0 open)"),
    (True, "Phone disconnected: code 1000, unpaired (0 open)"),  # the phone's reply to our 4401
])
async def test_a_phone_disconnect_logs_its_code_and_reason(phone, caplog, unpair, line):  # #916
    with caplog.at_level(logging.INFO, logger="arvex.phone"):
        ws, token, _ = await paired_socket(phone)
        await ws.send_json({"type": "ask", "text": "a secret dinner plan"})
        if unpair:
            phone.devices.forget_all()
            await ws.receive(timeout=2)
        else:
            await ws.close()
        lines = await disconnect_lines(caplog)
    assert lines == [line]
    assert not any(token in r.getMessage() or "dinner" in r.getMessage() for r in caplog.records)
    # The glitch watcher reads this line by its template, with the open count last.
    gone = [r for r in caplog.records if r.getMessage().startswith("Phone disconnected")]
    assert gone[0].msg == glitches.PHONE_GONE and gone[0].args[-1] == 0


class FakeSocket:
    def __init__(self, close_code=None, error=None):
        self.close_code, self.error = close_code, error

    def exception(self):
        return self.error


@pytest.mark.parametrize("ws, paired, failed, reason", [
    (FakeSocket(1000), True, None, "client closed"),
    (FakeSocket(1001), True, None, "client closed"),  # the page went away
    (FakeSocket(1006), True, None, "connection lost"),
    (FakeSocket(None), True, None, "connection lost"),
    (FakeSocket(1006, asyncio.TimeoutError("no pong")), True, None, "error TimeoutError"),  # heartbeat ran out
    (FakeSocket(1011), True, ConnectionResetError("secret text"), "error ConnectionResetError"),
    (FakeSocket(1000), True, asyncio.CancelledError(), "server shutdown"),
    (FakeSocket(4401), False, None, "unpaired"),
])
def test_the_disconnect_reason(ws, paired, failed, reason):
    assert _disconnect_reason(ws, paired, failed) == reason


async def test_a_phone_cannot_resume_tools_or_flood_arvex(phone):
    ws, _, _ = await paired_socket(phone)
    await ws.send_json({"type": "ask", "text": "ARVEX, resume tools."})
    assert "only be turned back on at the PC" in (await ws.receive_json(timeout=2))["message"]
    await ws.send_json({"type": "ask", "text": "one"})
    await ws.send_json({"type": "ask", "text": "two"})  # within a second of the first
    assert (await ws.receive_json(timeout=2))["message"] == "One message at a time, please."
    assert phone.received == [{"type": "ask", "text": "one", "remote": True}]
    await ws.close()


async def test_only_the_face_designs_are_served_from_web(phone):
    assert (await phone.get("/face/face-hologram.js")).status == 200
    assert (await phone.get("/face/index.html")).status == 404
    assert (await phone.get("/face/app.js")).status == 404


async def test_a_pairing_that_cannot_be_saved_is_taken_back(phone, monkeypatch):
    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(phone.devices, "save", broken)
    response = await phone.post("/api/pair", json={"code": phone.devices.new_code()})
    assert response.status == 500 and "couldn't save" in (await response.json())["error"]
    assert phone.devices.phones == []


async def test_the_phone_hears_the_clip_with_its_token(phone):
    ws, token, _ = await paired_socket(phone)
    phone.hub.clients.add(PCFace())  # the PC's face is open, so play() goes ahead
    play = asyncio.create_task(phone.hub.play(b"mp3-bytes", "Hello", timeout=2))
    speak = await ws.receive_json(timeout=2)
    assert speak["type"] == "speak" and speak["url"] == f"/api/audio/{speak['id']}"
    assert (await phone.get(speak["url"])).status == 401
    clip = await phone.get(speak["url"], headers={"Authorization": f"Bearer {token}"})
    assert await clip.read() == b"mp3-bytes"
    await phone.hub.handle_message({"type": "played", "id": speak["id"]})
    assert await play is True
    await ws.close()


async def test_the_phone_gets_the_pcs_opening_music_for_its_startup(devices, tmp_path):
    from arvex.opening import OpeningSound
    (tmp_path / "opening-collapse.mp3").write_bytes(b"collapse-mp3")
    opening = OpeningSound(tmp_path, "collapse", tmp_path / "opening.json")
    app = create_phone_app(UIHub(), devices, opening=lambda: opening)
    async with TestClient(TestServer(app)) as client:
        assert (await client.get("/api/opening")).status == 401
        auth = {"Authorization": f"Bearer {devices.pair(devices.new_code(), 'iPhone')}"}
        music = await client.get("/api/opening", headers=auth)
        assert music.status == 200 and music.content_type == "audio/mpeg"
        assert await music.read() == b"collapse-mp3"
        opening.change("off")  # "opening music off" at the PC silences the phone's startup too
        assert (await client.get("/api/opening", headers=auth)).status == 204


async def test_no_opening_music_before_arvex_is_ready(phone):
    token = phone.devices.pair(phone.devices.new_code(), "iPhone")
    assert (await phone.get("/api/opening", headers={"Authorization": f"Bearer {token}"})).status == 204


async def test_the_phone_gets_the_sand(phone):
    assert (await phone.get("/face/stream.js")).status == 200  # web/stream.js, for the startup sand
    assert "/face/stream.js" in await (await phone.get("/sw.js")).text()


async def test_a_phone_that_opens_late_sees_the_last_exchange(phone):
    await phone.hub.send_transcript("user", "Old question")
    await phone.hub.send_transcript("user", "What's on today?")
    await phone.hub.send_transcript("assistant", "A quiet afternoon.")
    ws, _, _ = await paired_socket(phone)
    assert (await ws.receive_json(timeout=2))["text"] == "What's on today?"
    assert (await ws.receive_json(timeout=2))["text"] == "A quiet afternoon."
    await ws.close()


async def test_mic_levels_are_thinned_out(phone):
    ws, _, _ = await paired_socket(phone)
    for _ in range(10):
        await phone.hub.send_level(0.5)
    await phone.hub.send_transcript("user", "done")
    got = []
    while True:
        msg = await ws.receive_json(timeout=2)
        got.append(msg["type"])
        if msg["type"] == "transcript":
            break
    assert got.count("level") == 1
    await ws.close()


# --- the skill ------------------------------------------------------------------------

@pytest.mark.parametrize("text, want", [
    ("ARVEX, pair my phone", "pair"),
    ("Pair my iPhone.", "pair"),
    ("connect a new phone please", "pair"),
    ("phone pairing code", "pair"),
    ("forget my phones", "forget"),
    ("unpair my phone", "forget"),
    ("forget all my phones", "forget"),
    ("what phone should I buy", None),
    ("pair my phone with the TV", None),
    ("call my phone", None),
    ("forget my password", None),
    ("my phone code is 1234", None),
    ("ARVEX, open toolbars", "toolbars on"),
    ("show the toolbar on my phone", "toolbars on"),
    ("open controls", "toolbars on"),
    ("close toolbars", "toolbars off"),
    ("hide the toolbars", "toolbars off"),
    ("open the door", None),
])
def test_skill_matches_only_its_commands(text, want):
    assert PhoneSkill().match(text) == want


def test_skill_is_off_unless_turned_on(monkeypatch):
    monkeypatch.delenv("ARVEX_PHONE", raising=False)
    assert PhoneSkill().setup(SkillContext(hub=UIHub())) is False


async def test_skill_gives_a_code_and_forgets_phones(tmp_path):
    skill = PhoneSkill()
    skill.devices = PhoneDevices(tmp_path / "phones.json")
    assert "isn't running" in await skill.run(SkillContext(), "pair")
    skill.ready = True
    skill.devices.phones = [{"token_sha256": str(n)} for n in range(10)]
    assert "Too many phones" in await skill.run(SkillContext(), "pair")
    skill.devices.phones = []
    said = await skill.run(SkillContext(), "pair")
    code = skill.devices.pending.code
    assert spoken_code(code) in said and "10 minutes" in said
    assert skill.devices.pair(code, "iPhone")
    assert await skill.run(SkillContext(), "forget") == "Done. I've unpaired your phone."
    assert await skill.run(SkillContext(), "forget") == "No phones were paired."


async def test_toolbars_open_and_close_on_the_phone(phone):
    ws, _token, _hello = await paired_socket(phone)
    skill = PhoneSkill()
    assert await skill.run(SkillContext(), "toolbars on") == "I can't reach your phone right now."
    assert await skill.run(SkillContext(hub=phone.hub), "toolbars on") == "Toolbars are open on your phone."
    assert await ws.receive_json(timeout=2) == {"type": "toolbars", "open": True}
    assert await skill.run(SkillContext(hub=phone.hub), "toolbars off") == "Toolbars hidden."
    assert await ws.receive_json(timeout=2) == {"type": "toolbars", "open": False}
    await ws.close()


async def test_a_phone_ping_gets_a_pong_and_asks_nothing(phone):
    ws, _token, _hello = await paired_socket(phone)
    await ws.send_json({"type": "ping"})
    assert await ws.receive_json(timeout=2) == {"type": "pong"}
    assert phone.received == []
    await ws.close()


async def test_skill_starts_the_server_on_its_port(monkeypatch, tmp_path, unused_tcp_port):
    monkeypatch.setenv("ARVEX_PHONE", "on")
    monkeypatch.setenv("ARVEX_PHONE_PORT", str(unused_tcp_port))
    monkeypatch.setattr(STORE, "path", tmp_path / "vapid.pem")  # never touch the real data/ folder
    monkeypatch.setattr(STORE, "_keys", None)
    skill = PhoneSkill()
    skill.devices = PhoneDevices(tmp_path / "phones.json")
    assert skill.setup(SkillContext(hub=UIHub())) is True
    for _ in range(200):
        if skill.ready:
            break
        await asyncio.sleep(0.01)
    assert skill.ready
    skill._task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await skill._task


# --- talking from the phone -------------------------------------------------------------

def voice_app(devices, heard="What's the weather?", decoder=None, transcriber=True):
    hub = UIHub()
    received = []
    hub.on_message(received.append)
    seen = []

    async def transcribe(audio):
        seen.append(audio)
        if isinstance(heard, Exception):
            raise heard
        return heard

    app = create_phone_app(hub, devices, transcribe=lambda: transcribe if transcriber else None,
                           decoder=decoder or (lambda data: np.ones(len(data) * 1000, dtype=np.float32)))
    return app, received, seen


async def post_voice(client, token, data=b"m4a-bytes"):
    return await client.post("/api/voice", data=data,
                              headers={"Authorization": f"Bearer {token}", "Content-Type": "audio/mp4"})


async def test_a_recording_is_transcribed_on_the_pc_and_asked(devices):
    app, received, seen = voice_app(devices)
    token = devices.pair(devices.new_code(), "iPhone")
    async with TestClient(TestServer(app)) as client:
        assert (await client.post("/api/voice", data=b"x")).status == 401
        response = await post_voice(client, token, b"x" * 2000)
        assert await response.json() == {"ok": True, "text": "What's the weather?"}
    assert received == [{"type": "ask", "text": "What's the weather?", "remote": True}]
    assert len(seen[0]) == VOICE_SECONDS * 16000  # long recordings are cut to a minute


async def test_saying_resume_on_the_phone_does_nothing(devices):
    app, received, _ = voice_app(devices, heard="Resume tools.")
    token = devices.pair(devices.new_code(), "iPhone")
    async with TestClient(TestServer(app)) as client:
        response = await post_voice(client, token)
        assert response.status == 403 and "at the PC" in (await response.json())["error"]
    assert received == []


async def test_silence_asks_nothing(devices):
    app, received, _ = voice_app(devices, heard="  ")
    token = devices.pair(devices.new_code(), "iPhone")
    async with TestClient(TestServer(app)) as client:
        assert (await (await post_voice(client, token)).json())["text"] == ""
    assert received == []


async def test_voice_failures_come_back_in_plain_words(devices):
    def bad_decoder(data):
        raise ValueError("not audio")

    app, received, _ = voice_app(devices, decoder=bad_decoder)
    token = devices.pair(devices.new_code(), "iPhone")
    async with TestClient(TestServer(app)) as client:
        response = await post_voice(client, token)
        assert response.status == 422 and "couldn't hear" in (await response.json())["error"]
        assert (await post_voice(client, token, b"")).status == 400

    app, received, _ = voice_app(devices, transcriber=False)
    async with TestClient(TestServer(app)) as client:
        response = await post_voice(client, token)
        assert response.status == 503 and "Type instead" in (await response.json())["error"]
    assert received == []


def test_decode_audio_reads_a_recording(tmp_path):
    pytest.importorskip("imageio_ffmpeg")
    import io
    import wave

    from arvex.phone import decode_audio

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(b"\x00\x10" * 2 * 44100)  # one second of stereo
    audio = decode_audio(buffer.getvalue())
    assert audio.dtype == np.float32 and abs(len(audio) - 16000) < 400
    with pytest.raises(OSError):
        decode_audio(b"not audio")


async def post_hands_free(client, token, data=b"wav-bytes"):
    return await client.post("/api/voice?listen=wake", data=data,
                             headers={"Authorization": f"Bearer {token}", "Content-Type": "audio/wav"})


@pytest.mark.parametrize("heard, want, asked", [
    ("ARVEX, what's the time?", {"ok": True, "text": "what's the time"}, ["what's the time"]),
    ("Hey Arvix, turn on the lights.", {"ok": True, "text": "turn on the lights"}, ["turn on the lights"]),
    ("Arvex.", {"ok": True, "text": "", "awake": True}, []),
    ("so what did you have for dinner", {"ok": True, "text": ""}, []),
    ("ARVEX, resume tools", None, []),
])
async def test_hands_free_only_passes_on_what_starts_with_the_wake_word(devices, heard, want, asked):
    app, received, seen = voice_app(devices, heard=heard)
    token = devices.pair(devices.new_code(), "iPhone")
    async with TestClient(TestServer(app)) as client:
        response = await post_hands_free(client, token)
        if want is None:
            assert response.status == 403
        else:
            assert await response.json() == want
    assert received == [{"type": "ask", "text": text, "remote": True} for text in asked]
    assert len(seen[0]) <= 15 * 16000  # hands-free clips are cut shorter than a tapped recording


@pytest.mark.parametrize("heard, data, want", [
    ("Arvix, what's the time?", b"wav-bytes", None),
    ("Harvest, what's the time?", b"wav-bytes", {"ok": True, "text": "", "near": True}),
    ("What's the time, ARVEX?", b"wav-bytes", {"ok": True, "text": "", "near": True}),
    ("", b"x" * 32, {"ok": True, "text": "", "near": True}),  # 2 s with no words: a mumble
    ("", b"x" * 8, {"ok": True, "text": ""}),  # 0.5 s with no words: a clap or a door
    ("so what did you have for dinner", b"wav-bytes", {"ok": True, "text": ""}),
    ("How are you?", b"wav-bytes", {"ok": True, "text": ""}),  # "are" scores 75 but isn't close
    ("Have you eaten?", b"wav-bytes", {"ok": True, "text": ""}),  # "have" scores 80 but isn't close
    ("It's arrived", b"wav-bytes", {"ok": True, "text": ""}),  # "arrived" scores 67, under the floor
])
async def test_the_phone_is_told_about_a_near_miss_only(devices, heard, data, want):
    app, received, _ = voice_app(devices, heard=heard)
    token = devices.pair(devices.new_code(), "iPhone")
    async with TestClient(TestServer(app)) as client:
        body = await (await post_hands_free(client, token, data)).json()
    if want is None:
        assert body["text"] and "near" not in body  # a real wake word goes straight through
    else:
        assert body == want and received == []


@pytest.mark.parametrize("heard, line", [
    ("so what did you have for dinner", "without the wake word (closest"),
    ("", "had no words in it"),
])
async def test_a_dropped_phone_clip_is_logged_without_its_words(devices, caplog, heard, line):
    app, received, _ = voice_app(devices, heard=heard)
    token = devices.pair(devices.new_code(), "iPhone")
    with caplog.at_level(logging.INFO, logger="arvex.phone"):
        async with TestClient(TestServer(app)) as client:
            assert (await post_hands_free(client, token)).status == 200
    lines = [r.getMessage() for r in caplog.records]
    assert any(line in text for text in lines)
    assert not any("dinner" in text for text in lines)  # never what was said
    assert received == []

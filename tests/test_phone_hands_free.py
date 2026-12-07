"""The PC side of phone hands-free (#1970): the follow-up window per phone, what a dropped clip leaves behind,
`/api/check`'s listening values and the hands-free voice command.
Fake clock, transcriber and decoder, aiohttp's test client: no mic, phone or network.
"""
# ruff: noqa: F811  (the socket tests take the imported `phone` fixture by name)

import asyncio
import logging
import types

import numpy as np
import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex.audio_noise import SegmenterConfig
from arvex.commands import stop_command, wake_command
from arvex.hub import UIHub
from arvex.phone import create_phone_app
from arvex.phone_limits import FOLLOW_GRACE_SECONDS, FORWARDED
from arvex.skills import SkillContext
from arvex.skills.phone import HANDS_FREE_AT_PC, HANDS_FREE_SAID, PhoneSkill
from arvex.voiceid_lock import SpeakerResult

from .test_phone import devices, paired_socket, phone  # noqa: F401  (fixtures)

FOLLOW = 6.0
DROPPED = {"ok": True, "text": "", "dropped": True}


class Phone:
    """A phone app whose transcriber says `self.heard`, and every message the hub sent or was asked."""

    def __init__(self, devices, follow_up_seconds=FOLLOW):
        self.hub = UIHub()
        self.received: list[dict] = []
        self.sent: list[dict] = []
        self.hub.on_message(self.received.append)
        self.hub.watch(self.sent.append)
        self.heard = ""
        self.devices = devices

        async def transcribe(audio):
            return self.heard

        self.app = create_phone_app(self.hub, devices, transcribe=lambda: transcribe,
                                    follow_up_seconds=follow_up_seconds,
                                    decoder=lambda data: np.ones(len(data) * 1000, dtype=np.float32))

    def pair(self) -> str:
        return self.devices.pair(self.devices.new_code(), "iPhone")

    async def say(self, client, token, heard, mode="follow"):
        self.heard = heard
        response = await client.post(f"/api/voice?listen={mode}", data=b"wav-bytes",
                                      headers={"Authorization": f"Bearer {token}", "Content-Type": "audio/wav"})
        assert response.status == 200
        return await response.json()

    async def reply(self, *states):
        """ARVEX answering: the states the assistant would send for one turn."""
        for state in states or ("thinking", "speaking", "idle"):
            await self.hub.set_state(state)

    def asked(self) -> list[str]:
        return [m["text"] for m in self.received if m.get("type") == "ask"]


async def started(p, client, token):
    """One hands-free turn asked with the wake word and answered, so this phone's window is open."""
    assert (await p.say(client, token, "ARVEX, what's the time?", "wake"))["text"] == "what's the time"
    await p.reply()


# --- the follow-up window -------------------------------------------------------------------------

async def test_a_follow_up_inside_the_window_needs_no_wake_word_and_chains(devices):
    p = Phone(devices)
    token = p.pair()
    async with TestClient(TestServer(p.app)) as client:
        await started(p, client, token)
        devices.clock.now += FOLLOW + FOLLOW_GRACE_SECONDS  # the last moment it is still open
        assert await p.say(client, token, "And tomorrow?") == {"ok": True, "text": "And tomorrow?"}
        await p.reply()
        assert await p.say(client, token, "And the day after?") == {"ok": True, "text": "And the day after?"}
    assert p.asked() == ["what's the time", "And tomorrow?", "And the day after?"]


async def test_one_second_past_the_window_the_wake_word_is_needed_again(devices):
    p = Phone(devices)
    token = p.pair()
    async with TestClient(TestServer(p.app)) as client:
        await started(p, client, token)
        devices.clock.now += FOLLOW + FOLLOW_GRACE_SECONDS + 1
        assert await p.say(client, token, "And tomorrow?") == DROPPED
        assert await p.say(client, token, "Harvest, and tomorrow?") == DROPPED  # no "say ARVEX" hint either
        assert await p.say(client, token, "ARVEX, and tomorrow?") == {"ok": True, "text": "and tomorrow"}
        assert await p.say(client, token, "Arvex.") == {"ok": True, "text": "", "awake": True}
    assert p.asked() == ["what's the time", "and tomorrow"]


async def test_another_phones_window_does_not_open_this_one(devices):
    p = Phone(devices)
    mine, other = p.pair(), p.pair()
    async with TestClient(TestServer(p.app)) as client:
        await started(p, client, mine)
        assert await p.say(client, other, "And tomorrow?") == DROPPED
    assert p.asked() == ["what's the time"]


@pytest.mark.parametrize("state", ["thinking", "speaking", "listening"])
async def test_no_follow_up_while_arvex_is_not_idle(devices, state):
    p = Phone(devices)
    token = p.pair()
    async with TestClient(TestServer(p.app)) as client:
        await started(p, client, token)
        await p.hub.set_state(state)  # e.g. its own voice still playing: never taken as a command
        assert await p.say(client, token, "And tomorrow?") == DROPPED
        await p.hub.set_state("idle")
        assert (await p.say(client, token, "And tomorrow?"))["text"] == "And tomorrow?"


async def test_an_idle_before_the_turn_was_seen_busy_opens_nothing(devices):
    p = Phone(devices)
    token = p.pair()
    async with TestClient(TestServer(p.app)) as client:
        assert (await p.say(client, token, "ARVEX, what's the time?", "wake"))["text"]
        await p.reply("idle")  # sent before the turn started: pending never jumps to done
        assert await p.say(client, token, "And tomorrow?") == DROPPED
    # The window is opened by a hands-free command only: a Talk clip (no `listen`) is unchanged and opens none.
    p2 = Phone(devices)
    token2 = p2.pair()
    async with TestClient(TestServer(p2.app)) as client:
        p2.heard = "What's the time?"
        await client.post("/api/voice", data=b"x", headers={"Authorization": f"Bearer {token2}"})
        await p2.reply()
        assert await p2.say(client, token2, "And tomorrow?") == DROPPED


async def test_a_follow_clip_with_no_words_is_dropped_quietly(devices):
    p = Phone(devices)
    token = p.pair()
    async with TestClient(TestServer(p.app)) as client:
        await started(p, client, token)
        assert await p.say(client, token, "  ") == DROPPED  # never "near": the phone says nothing
        assert (await p.say(client, token, "And tomorrow?"))["text"] == "And tomorrow?"  # the window stays open


@pytest.mark.parametrize("mode", ["wake", "Follow", "follow-up", "direct", "1"])
async def test_any_other_listen_value_takes_the_wake_path(devices, mode):
    p = Phone(devices)
    token = p.pair()
    async with TestClient(TestServer(p.app)) as client:
        await started(p, client, token)  # even with this phone's window open
        assert await p.say(client, token, "And tomorrow?", mode) == {"ok": True, "text": ""}
    assert p.asked() == ["what's the time"]


async def test_the_kill_switch_and_forgetting_phones_shut_every_window(devices):
    p = Phone(devices)
    token = p.pair()
    async with TestClient(TestServer(p.app)) as client:
        await started(p, client, token)
        await p.hub.set_paused(True)
        assert await p.say(client, token, "And tomorrow?") == DROPPED
        await p.hub.set_paused(False)
        await started(p, client, token)
        devices.forget_all()
        token = p.pair()
        await started(p, client, token)
        devices.forget_all()
        token = p.pair()  # a new token on a phone that had a window: it must start over
        assert await p.say(client, token, "And tomorrow?") == DROPPED


async def test_the_window_follows_arvex_follow_up_seconds(devices):
    p = Phone(devices, follow_up_seconds=2.0)
    token = p.pair()
    async with TestClient(TestServer(p.app)) as client:
        await started(p, client, token)
        devices.clock.now += 2.0 + FOLLOW_GRACE_SECONDS + 1  # still inside a 6 s window, but not this 2 s one
        assert await p.say(client, token, "And tomorrow?") == DROPPED
    p = Phone(devices, follow_up_seconds=0)  # follow-ups switched off: no grace either
    token = p.pair()
    async with TestClient(TestServer(p.app)) as client:
        await started(p, client, token)
        assert await p.say(client, token, "And tomorrow?") == DROPPED


# --- nothing is kept from a dropped clip ----------------------------------------------------------

async def test_dropped_clips_leave_no_words_anywhere(devices, caplog, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    before = sorted(tmp_path.rglob("*"))
    p = Phone(devices)
    token = p.pair()
    with caplog.at_level(logging.DEBUG):
        async with TestClient(TestServer(p.app)) as client:
            assert await p.say(client, token, "my secret dinner plans", "wake") == {"ok": True, "text": ""}
            await started(p, client, token)
            devices.clock.now += FOLLOW + FOLLOW_GRACE_SECONDS + 1
            assert await p.say(client, token, "my secret dinner plans") == DROPPED  # a late follow clip
    assert not any("dinner" in r.getMessage() for r in caplog.records)  # the log: never what was said
    assert not any("dinner" in str(m) for m in p.sent + p.received)  # no transcript, history or face message
    assert p.asked() == ["what's the time"]
    assert sorted(tmp_path.rglob("*")) == before  # nothing written to disk


# --- /api/check --------------------------------------------------------------------------------------

async def test_check_gives_the_pcs_listening_values(devices):
    p = Phone(devices, follow_up_seconds=4.5)
    token = p.pair()
    vad = SegmenterConfig()
    async with TestClient(TestServer(p.app)) as client:
        body = await (await client.get("/api/check", headers={"Authorization": f"Bearer {token}"})).json()
    assert body == {"ok": True, "state": "idle", "paused": False, "follow_up_seconds": 4.5,
                    "vad": {"threshold": vad.threshold, "min_rms": vad.min_rms,
                            "silence_ms": round(vad.silence_seconds * 1000)}}


async def test_check_gives_the_values_the_pc_mic_was_set_to(devices, monkeypatch):
    """ARVEX_VAD_THRESHOLD / ARVEX_SILENCE_SECONDS reach the phone too, not SegmenterConfig's defaults."""
    built = []
    monkeypatch.setenv("ARVEX_PHONE", "on")
    monkeypatch.setattr(PhoneSkill, "_serve", lambda self, app, port: asyncio.sleep(0, built.append(app)))
    settings = types.SimpleNamespace(vad_threshold=3.5, silence_seconds=1.0, follow_up_seconds=FOLLOW)
    skill = PhoneSkill()
    skill.devices = devices
    assert skill.setup(SkillContext(hub=UIHub(), settings=settings))
    await skill._task
    token = devices.pair(devices.new_code(), "iPhone")
    async with TestClient(TestServer(built[0])) as client:
        body = await (await client.get("/api/check", headers={"Authorization": f"Bearer {token}"})).json()
    assert body["vad"] == {"threshold": 3.5, "min_rms": SegmenterConfig().min_rms, "silence_ms": 1000}


# --- the voice command ----------------------------------------------------------------------------

@pytest.mark.parametrize("text, want", [
    ("ARVEX, turn off hands-free", "hands_free off"),
    ("turn hands free off", "hands_free off"),
    ("hands-free off on my phone", "hands_free off"),
    ("stop handsfree", "hands_free off"),
    ("turn on hands-free", "hands_free on"),
    ("turn hands-free on on my iPhone", "hands_free on"),
    ("start hands-free mode", "hands_free on"),
    ("hands free on", "hands_free on"),
    ("stop listening", None),
    ("go quiet", None),
    ("turn off the hands-free kit in my car", None),
    ("is hands-free on", None),
])
def test_hands_free_phrases_match_strictly(text, want):
    assert PhoneSkill().match(text) == want
    assert PhoneSkill().tier_for(want).name == "SAFE" if want else True


def test_stop_listening_keeps_its_meaning():
    for said in ("stop listening for your name", "go quiet"):  # the PC's wake word, as before
        assert wake_command(said) == "off" and PhoneSkill().match(said) is None
    assert wake_command("stop listening") is None and PhoneSkill().match("stop listening") is None
    for said in ("turn off hands-free", "stop hands-free"):  # and the new phrases are nobody else's
        assert wake_command(said) is None and stop_command(said) is None


def remote() -> SpeakerResult:
    return SpeakerResult("unknown", "remote", None, "voice_lock_off")


async def asked_over_socket(phone, ws, text):
    await ws.send_json({"type": "ask", "text": text})
    for _ in range(200):  # until the server has passed it on
        if any(m.get("text") == text for m in phone.received):
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the ask never reached the hub")


async def nothing_more(ws):
    with pytest.raises(asyncio.TimeoutError):
        await ws.receive_json(timeout=0.3)


async def test_hands_free_said_to_the_phone_switches_only_that_phone(phone):
    assert "hands_free" in FORWARDED
    ws, _token, _hello = await paired_socket(phone)
    other, _other_token, _other_hello = await paired_socket(phone)  # a second phone, say an iPad in a bedroom
    skill = PhoneSkill()
    ctx = SkillContext(hub=phone.hub)
    ctx.speaker = remote()
    await asked_over_socket(phone, ws, "turn off hands-free")
    assert await skill.run(ctx, "hands_free off") == HANDS_FREE_SAID[False]
    assert await ws.receive_json(timeout=2) == {"type": "hands_free", "on": False}
    assert await skill.run(ctx, "hands_free on") == HANDS_FREE_SAID[True]
    assert await ws.receive_json(timeout=2) == {"type": "hands_free", "on": True}
    await nothing_more(other)  # its mic never opens from another phone's command
    await ws.close()
    await other.close()


async def test_hands_free_goes_to_the_phone_whose_clip_or_shortcut_asked(devices):
    p = Phone(devices)
    token, other = p.pair(), p.pair()
    async with TestClient(TestServer(p.app)) as client:
        sockets = {}
        for name, t in (("asker", token), ("other", other)):
            sockets[name] = await client.ws_connect("/api/ws")
            await sockets[name].send_json({"type": "hello", "token": t})
            await sockets[name].receive_json(timeout=2)
        await p.say(client, token, "ARVEX, turn on hands-free", "wake")
        await p.hub.broadcast({"type": "hands_free", "on": True})
        assert await sockets["asker"].receive_json(timeout=2) == {"type": "hands_free", "on": True}
        await nothing_more(sockets["other"])

        async def ask_by_shortcut(text):  # the Shortcut's /api/ask, answered so it returns
            reply = asyncio.ensure_future(client.post("/api/ask", json={"text": text},
                                                      headers={"Authorization": f"Bearer {other}"}))
            for _ in range(200):
                if any(m.get("text") == text for m in p.received):
                    break
                await asyncio.sleep(0.01)
            p.hub.turns.finish(p.received[-1]["turn"], "Done.")
            assert (await reply).status == 200

        await ask_by_shortcut("turn off hands-free")
        await p.hub.broadcast({"type": "hands_free", "on": False})
        assert await sockets["other"].receive_json(timeout=2) == {"type": "hands_free", "on": False}
        await nothing_more(sockets["asker"])
        for ws in sockets.values():
            await ws.close()


async def test_hands_free_goes_to_no_phone_before_any_phone_asked(phone):
    ws, _token, _hello = await paired_socket(phone)
    await phone.hub.broadcast({"type": "hands_free", "on": True})
    await nothing_more(ws)
    await ws.close()


@pytest.mark.parametrize("trigger", ["wake", "typed", "hotkey", ""])
async def test_hands_free_said_at_the_pc_changes_no_phone(trigger):
    hub = UIHub()
    sent = []
    hub.watch(sent.append)
    ctx = SkillContext(hub=hub)
    ctx.speaker = SpeakerResult("unknown", trigger, None, "voice_lock_off") if trigger else None
    for request in ("hands_free on", "hands_free off"):
        assert await PhoneSkill().run(ctx, request) == HANDS_FREE_AT_PC
    assert sent == []

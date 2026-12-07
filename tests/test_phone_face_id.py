"""Approving a Confirm-tier action from the phone with Face ID (#14): the real assistant, phone server and voice
command, with a software ES256 authenticator (tests/test_passkey.py). No phone, mic or API key."""

import asyncio
import json
import logging
import os

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex.assistant import Assistant
from arvex.confirm import PHONE, PLAYED, Heard, SpokenConfirmer
from arvex.passkey import FLAG_UP, from_b64url
from arvex.phone import ALREADY_ANSWERED, APPROVE_AT_PC, FACE_ID_FAILED, PhoneDevices, create_phone_app
from arvex.skills import SkillContext
from arvex.skills.phone import AssistantApprover
from arvex.skills.phone_face_id import (
    SAID_AT_PC,
    SAID_NO_HOST,
    SAID_NO_PHONE,
    SAID_OPEN,
    PhoneFaceIdSkill,
)
from arvex.tools import Tier

from .fakes import FakeMic, FakeSynth, FakeTranscriber
from .test_confirm import (  # noqa: F401  (running is a fixture)
    FAST_VAD,
    AskingBrain,
    FakeClock,
    FakeIO,
    Text,
    running,
    wait_for,
)
from .test_passkey import RP_ID, FakeAuthenticator
from .test_phone_confirm import Hub, everything, next_of, open_socket


def make_office(running, tmp_path, host=RP_ID, tier=Tier.CONFIRM):  # noqa: F811
    hub = Hub()
    brain = AskingBrain(tier)
    assistant = running(Assistant(hub, brain, FakeSynth(), FakeTranscriber([]), FakeMic(),
                                  segmenter_config=FAST_VAD, follow_up_seconds=0))
    brain.confirm = assistant.confirm_tool
    devices = PhoneDevices(tmp_path / "phones.json")
    app = create_phone_app(hub, devices, face="hologram", host_name=host,
                           approver=AssistantApprover(SkillContext(assistant=assistant)))
    return app, devices, assistant, brain, hub


@pytest.fixture
async def office(running, tmp_path):  # noqa: F811
    app, devices, assistant, brain, hub = make_office(running, tmp_path)
    async with TestClient(TestServer(app)) as client:
        client.token = devices.pair(devices.new_code(), "Dilshan's iPhone")
        client.devices, client.assistant, client.brain, client.hub = devices, assistant, brain, hub
        client.auth = FakeAuthenticator()
        await wait_for(lambda: hub.state == "idle")
        yield client


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


async def register(client, auth=None, token=None, **knobs):
    """Run the phone's setup: options, then the authenticator's answer. Returns the register response."""
    auth, token = auth or client.auth, token or client.token
    options = await client.post("/api/passkey/options", headers=bearer(token))
    assert options.status == 200, await options.text()
    body = (await options.json())["options"]
    answer = auth.create(from_b64url(body["challenge"]), **knobs)
    return await client.post("/api/passkey/register", json=answer, headers=bearer(token))


async def set_up(client):
    client.devices.open_passkey_setup()
    response = await register(client)
    assert response.status == 200 and (await response.json()) == {"ok": True}


async def question(client):
    ws = await open_socket(client)
    client.assistant.ask("send it")
    return ws, await next_of(ws, "confirm")


def approve_message(client, confirm, challenge=None, **knobs):
    challenge = challenge if challenge is not None else from_b64url(confirm["webauthn"]["challenge"])
    return {"type": "confirm_approve", "id": confirm["id"], "assertion": client.auth.get(challenge, **knobs)}


# --- the confirmer --------------------------------------------------------------------------------------------

async def confirm_with_phone(tier, lock_on=False):
    clock = FakeClock()
    io = FakeIO(clock, PLAYED, [Heard(PHONE)])
    return await SpokenConfirmer(io, clock, lock_on=lambda: lock_on)(Text(), {}, tier)


async def test_a_phone_answer_approves_confirm_tier():
    assert await confirm_with_phone(Tier.CONFIRM)


async def test_a_phone_answer_is_not_enough_for_strong_or_under_voice_lock():
    assert not await confirm_with_phone(Tier.STRONG)  # ignored; the question then times out
    assert not await confirm_with_phone(Tier.CONFIRM, lock_on=True)


# --- registering ------------------------------------------------------------------------------------------

async def test_setup_stores_only_the_credential_id_key_and_count(office):
    await set_up(office)
    saved = json.loads(office.devices.path.read_text(encoding="utf-8"))["phones"][0]["passkey"]
    assert set(saved) == {"cred_id", "spki", "sign_count", "user_handle"}
    assert from_b64url(saved["cred_id"]) == office.auth.cred_id and from_b64url(saved["spki"]) == office.auth.spki()
    office.devices.open_passkey_setup()  # a successful setup closes the window; say it again
    options = await office.post("/api/passkey/options", headers=bearer(office.token))
    sent = (await options.json())["options"]
    assert sent["rp"]["id"] == RP_ID and sent["authenticatorSelection"]["userVerification"] == "required"
    assert from_b64url(sent["user"]["id"]) == from_b64url(saved["user_handle"])  # again: replaces, one per phone


async def test_setup_is_refused_unless_said_at_the_pc_first(office):
    response = await office.post("/api/passkey/options", headers=bearer(office.token))
    assert response.status == 409 and office.devices.passkey(office.token) is None


async def test_setup_needs_a_paired_phone(office):
    office.devices.open_passkey_setup()
    assert (await office.post("/api/passkey/options", headers=bearer("not a token"))).status == 401
    assert (await office.post("/api/passkey/register", json={}, headers=bearer("not a token"))).status == 401


async def test_setup_without_arvex_phone_host_is_refused(running, tmp_path):  # noqa: F811
    app, devices, *_ = make_office(running, tmp_path, host="")
    async with TestClient(TestServer(app)) as client:
        token = devices.pair(devices.new_code(), "iPhone")
        devices.open_passkey_setup()
        response = await client.post("/api/passkey/options", headers=bearer(token))
        assert response.status == 409 and "ARVEX_PHONE_HOST" in (await response.json())["error"]


async def test_a_setup_answer_works_once_and_a_bad_one_stores_nothing(office):
    office.devices.open_passkey_setup()
    bad = await register(office, flags=FLAG_UP | 0x40)  # no user verification
    assert bad.status == 400 and office.devices.passkey(office.token) is None
    options = await office.post("/api/passkey/options", headers=bearer(office.token))
    answer = office.auth.create(from_b64url((await options.json())["options"]["challenge"]))
    assert (await office.post("/api/passkey/register", json=answer, headers=bearer(office.token))).status == 200
    again = await office.post("/api/passkey/register", json=answer, headers=bearer(office.token))
    assert again.status == 409


async def test_setup_closes_with_its_window(office):
    office.devices.open_passkey_setup(seconds=0)
    assert (await office.post("/api/passkey/options", headers=bearer(office.token))).status == 409


async def test_a_successful_setup_closes_the_window_for_every_phone(office, caplog):
    caplog.set_level(logging.INFO)
    other = office.devices.pair(office.devices.new_code(), "Other phone")
    await set_up(office)
    assert office.devices.passkey_setup_left() == 0
    assert (await office.post("/api/passkey/options", headers=bearer(other))).status == 409
    assert (await office.post("/api/passkey/options", headers=bearer(office.token))).status == 409
    assert "Dilshan's iPhone set up its Face ID passkey" in caplog.text
    office.devices.open_passkey_setup()
    assert (await register(office)).status == 200
    assert "Dilshan's iPhone replaced its Face ID passkey" in caplog.text


async def test_a_failed_setup_keeps_the_window_open(office):
    office.devices.open_passkey_setup()
    assert (await register(office, flags=FLAG_UP | 0x40)).status == 400
    assert office.devices.passkey_setup_left() > 0


async def test_a_phone_that_opens_during_setup_is_offered_it(office):
    office.devices.open_passkey_setup()
    ws = await open_socket(office)
    setup = await next_of(ws, "passkey_setup")
    assert 0 < setup["seconds"] <= 120


# --- approving --------------------------------------------------------------------------------------------

async def test_face_id_approves_a_confirm_action_and_it_runs(office):
    await set_up(office)
    ws, confirm = await question(office)
    assert confirm["webauthn"]["rp_id"] == RP_ID
    assert from_b64url(confirm["webauthn"]["cred_id"]) == office.auth.cred_id
    await ws.send_json(approve_message(office, confirm))
    done = await next_of(ws, "confirm_done")
    assert done == {"type": "confirm_done", "id": confirm["id"], "result": "approved"}
    await wait_for(lambda: office.brain.ran == ["send it"])


async def test_a_phone_without_a_passkey_keeps_approve_at_the_pc(office):
    ws, confirm = await question(office)
    assert "webauthn" not in confirm
    await ws.send_json({"type": "confirm_approve", "id": confirm["id"], "assertion": {}})
    assert (await next_of(ws, "error"))["message"] == APPROVE_AT_PC
    office.assistant.stop()
    assert (await next_of(ws, "confirm_done"))["result"] == "cancelled" and office.brain.ran == []


async def test_deny_with_a_passkey_runs_nothing(office):
    await set_up(office)
    ws, confirm = await question(office)
    await ws.send_json({"type": "confirm_deny", "id": confirm["id"]})
    assert (await next_of(ws, "confirm_done"))["result"] == "cancelled"
    await asyncio.sleep(0.2)
    assert office.brain.ran == []


async def test_no_answer_times_out_as_denied_and_a_late_face_id_does_nothing(office):
    await set_up(office)
    office.assistant.confirmer._timeout = 0.3
    ws, confirm = await question(office)
    assert (await next_of(ws, "confirm_done"))["result"] == "timeout"
    await ws.send_json(approve_message(office, confirm))
    assert (await next_of(ws, "error"))["message"] == ALREADY_ANSWERED
    await asyncio.sleep(0.2)
    assert office.brain.ran == []


async def test_once_answered_at_the_pc_a_late_phone_answer_is_ignored(office):
    await set_up(office)
    ws, confirm = await question(office)
    office.assistant.stop()  # Escape at the PC answers first
    assert (await next_of(ws, "confirm_done"))["result"] == "cancelled"
    await ws.send_json(approve_message(office, confirm))
    assert (await next_of(ws, "error"))["message"] == ALREADY_ANSWERED
    await asyncio.sleep(0.2)
    assert office.brain.ran == []


async def test_a_replayed_assertion_does_not_approve_the_next_question(office):
    await set_up(office)
    ws, first = await question(office)
    captured = approve_message(office, first)
    await ws.send_json(captured)
    await next_of(ws, "confirm_done")
    await wait_for(lambda: office.brain.ran == ["send it"])
    await wait_for(lambda: office.hub.state == "idle")
    office.assistant.ask("send it")
    second = await next_of(ws, "confirm")
    await ws.send_json({**captured, "id": second["id"]})  # the old signature, sent for the new question
    assert (await next_of(ws, "error"))["message"] == FACE_ID_FAILED
    await ws.send_json(captured)  # and for the old question again
    assert (await next_of(ws, "error"))["message"] == ALREADY_ANSWERED
    office.assistant.stop()
    assert (await next_of(ws, "confirm_done"))["result"] == "cancelled"
    assert office.brain.ran == ["send it"]


async def test_a_wrong_challenge_is_refused_and_uses_up_the_try(office):
    await set_up(office)
    ws, confirm = await question(office)
    await ws.send_json(approve_message(office, confirm, challenge=os.urandom(32)))
    assert (await next_of(ws, "error"))["message"] == FACE_ID_FAILED
    await ws.send_json(approve_message(office, confirm))  # even a good one now: single use, pass or fail
    assert (await next_of(ws, "error"))["message"] == ALREADY_ANSWERED
    assert office.assistant.confirmer.current_id == confirm["id"]  # the spoken answer still works
    office.assistant.stop()
    await next_of(ws, "confirm_done")
    assert office.brain.ran == []


async def test_a_reconnecting_phone_is_not_offered_a_second_try(office):
    await set_up(office)
    ws, confirm = await question(office)
    await ws.send_json(approve_message(office, confirm, challenge=os.urandom(32)))
    await next_of(ws, "error")
    again = await open_socket(office)
    resent = await next_of(again, "confirm")
    assert resent["id"] == confirm["id"] and "webauthn" not in resent
    office.assistant.stop()


async def test_a_wrong_id_is_refused(office):
    await set_up(office)
    ws, confirm = await question(office)
    await ws.send_json({**approve_message(office, confirm), "id": "someotherid"})
    assert (await next_of(ws, "error"))["message"] == ALREADY_ANSWERED
    assert office.assistant.confirmer.current_id == confirm["id"] and office.brain.ran == []
    office.assistant.stop()


@pytest.mark.parametrize("knobs", [
    {"origin": "https://evil.ts.net"},
    {"rp_id": "evil.ts.net"},
    {"flags": FLAG_UP},  # no user verification: Face ID wasn't used
    {"signer": "other"},
])
async def test_a_bad_assertion_is_refused_and_nothing_runs(office, knobs):
    from cryptography.hazmat.primitives.asymmetric import ec
    if knobs.get("signer") == "other":
        knobs = {"signer": ec.generate_private_key(ec.SECP256R1())}
    await set_up(office)
    ws, confirm = await question(office)
    await ws.send_json(approve_message(office, confirm, **knobs))
    assert (await next_of(ws, "error"))["message"] == FACE_ID_FAILED
    await asyncio.sleep(0.2)
    assert office.assistant.confirmer.current_id == confirm["id"] and office.brain.ran == []
    office.assistant.stop()


async def test_a_strong_question_gets_no_face_id_and_cannot_be_approved(office):
    office.brain.tier = Tier.STRONG
    await set_up(office)
    ws, confirm = await question(office)
    assert confirm["tier"] == "strong" and "webauthn" not in confirm
    await ws.send_json({"type": "confirm_approve", "id": confirm["id"], "assertion": {}})
    assert (await next_of(ws, "error"))["message"] == ALREADY_ANSWERED
    assert office.assistant.approve_from_phone(confirm["id"], "iPhone") == "refused"
    await asyncio.sleep(0.2)
    assert office.assistant.confirmer.current_id == confirm["id"] and office.brain.ran == []
    office.assistant.stop()


async def test_a_blocked_action_never_asks_so_a_phone_cannot_approve_it(office):
    office.brain.tier = Tier.BLOCKED
    await set_up(office)
    ws = await open_socket(office)
    office.assistant.ask("send it")
    await asyncio.sleep(0.5)
    seen = await everything(ws)
    assert all(m["type"] != "confirm" for m in seen)
    await ws.send_json({"type": "confirm_approve", "id": "anything", "assertion": {}})
    assert (await next_of(ws, "error"))["message"] == ALREADY_ANSWERED
    assert office.brain.ran == []


async def test_voice_lock_keeps_approvals_at_the_pc(office, monkeypatch):
    await set_up(office)
    # Voice lock on for the question only (the fake brain can't run a whole voice-locked turn).
    monkeypatch.setattr(office.assistant.confirmer, "_lock_on", lambda: True)
    monkeypatch.setattr(office.assistant, "phone_approval_allowed", lambda: False)
    ws, confirm = await question(office)
    assert "webauthn" not in confirm
    assert office.assistant.approve_from_phone(confirm["id"], "iPhone") == "locked"
    await asyncio.sleep(0.2)
    assert office.assistant.confirmer.current_id == confirm["id"] and office.brain.ran == []
    office.assistant.stop()


async def test_a_paired_phone_cannot_use_another_phones_passkey(office):
    await set_up(office)
    other = office.devices.pair(office.devices.new_code(), "Other phone")
    ws = await open_socket(office)
    other_ws = await office.ws_connect("/api/ws")
    await other_ws.send_json({"type": "hello", "token": other})
    office.assistant.ask("send it")
    mine, theirs = await next_of(ws, "confirm"), await next_of(other_ws, "confirm")
    assert "webauthn" in mine and "webauthn" not in theirs
    await other_ws.send_json(approve_message(office, mine))
    assert (await next_of(other_ws, "error"))["message"] == APPROVE_AT_PC
    office.assistant.stop()
    await next_of(ws, "confirm_done")
    assert office.brain.ran == []


async def test_unpairing_deletes_the_passkey_and_cuts_the_phone_off(office):
    await set_up(office)
    office.devices.unpair(office.token)
    assert office.devices.passkey(office.token) is None
    ws = await office.ws_connect("/api/ws")
    await ws.send_json({"type": "hello", "token": office.token})
    await ws.receive(timeout=2)
    assert ws.close_code == 4401
    office.devices.open_passkey_setup()
    assert (await office.post("/api/passkey/options", headers=bearer(office.token))).status == 401


async def test_forget_my_phones_deletes_every_passkey(office):
    await set_up(office)
    office.devices.forget_all()
    office.devices.save()
    assert "passkey" not in office.devices.path.read_text(encoding="utf-8")
    assert office.devices.passkey_setup_left() == 0


async def test_no_assertion_key_challenge_or_token_reaches_the_log(office, caplog):
    caplog.set_level(logging.DEBUG)
    await set_up(office)
    ws, confirm = await question(office)
    good = approve_message(office, confirm)
    await ws.send_json({**good, "assertion": {**good["assertion"], "signature": good["assertion"]["auth_data"]}})
    await next_of(ws, "error")
    await wait_for(lambda: office.hub.state == "listening")
    office.assistant.stop()
    await next_of(ws, "confirm_done")
    ws2, confirm2 = await question(office)
    await ws2.send_json(approve_message(office, confirm2))
    await next_of(ws2, "confirm_done")
    text = caplog.text
    assert "Face ID approval refused (signature)" in text and "Confirmed from phone (Dilshan's iPhone)" in text
    secrets_seen = [office.token, confirm["webauthn"]["challenge"], confirm2["webauthn"]["challenge"],
                    good["assertion"]["signature"], good["assertion"]["client_data"], good["assertion"]["auth_data"],
                    confirm["webauthn"]["cred_id"]]
    assert not [s for s in secrets_seen if s in text]
    assert office.auth.spki().hex() not in text


# --- the voice command ------------------------------------------------------------------------------------

class SpeakerFrom:
    def __init__(self, trigger):
        self.trigger = trigger


@pytest.fixture
def skill(monkeypatch, tmp_path):
    monkeypatch.setenv("ARVEX_PHONE", "on")
    monkeypatch.setenv("ARVEX_PHONE_HOST", RP_ID)
    face_id = PhoneFaceIdSkill()
    face_id.devices = PhoneDevices(tmp_path / "phones.json")
    assert face_id.setup(SkillContext())
    return face_id


class Broadcasts:
    def __init__(self):
        self.sent = []

    async def broadcast(self, message):
        self.sent.append(message)


@pytest.mark.parametrize("said", ["set up Face ID on my phone", "ARVEX, set up face ID on my iPhone",
                                  "register Face ID", "set up face id approvals"])
def test_the_command_is_heard(skill, said):
    assert skill.match(said) == "setup"


@pytest.mark.parametrize("said", ["what is face id", "set up my phone", "face id"])
def test_other_words_are_not_the_command(skill, said):
    assert skill.match(said) is None


def test_the_command_is_confirm_tier_and_needs_to_know_the_source(skill):
    assert skill.tier_for("setup") is Tier.CONFIRM and skill.needs_speaker


async def test_the_command_opens_setup_at_the_pc_only(skill):
    hub = Broadcasts()
    assert await skill.run(SkillContext(hub=hub, speaker=SpeakerFrom("remote")), "setup") == SAID_AT_PC
    assert await skill.run(SkillContext(hub=hub, speaker=SpeakerFrom("wake")), "setup") == SAID_NO_PHONE
    skill.devices.pair(skill.devices.new_code(), "iPhone")
    assert skill.devices.passkey_setup_left() == 0 and hub.sent == []
    assert await skill.run(SkillContext(hub=hub, speaker=SpeakerFrom("wake")), "setup") == SAID_OPEN
    assert hub.sent == [{"type": "passkey_setup", "seconds": 120}] and skill.devices.passkey_setup_left() > 100


async def test_the_command_needs_arvex_phone_host(skill, monkeypatch):
    monkeypatch.setenv("ARVEX_PHONE_HOST", "https://pc.ts.net/")
    assert skill.setup(SkillContext())
    skill.devices.pair(skill.devices.new_code(), "iPhone")
    assert await skill.run(SkillContext(hub=Broadcasts(), speaker=SpeakerFrom("wake")), "setup") == SAID_NO_HOST


def test_the_command_is_off_without_the_phone_app(monkeypatch):
    monkeypatch.delenv("ARVEX_PHONE", raising=False)
    assert not PhoneFaceIdSkill().setup(SkillContext())

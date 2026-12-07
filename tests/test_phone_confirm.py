"""Confirmation questions over the phone link (#106): the phone sees them and can deny, never approve."""

import asyncio

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex.assistant import Assistant
from arvex.confirm import ERROR, ESCAPE, FAILED, PLAYED, SPEECH, TYPED, Heard, SpokenConfirmer
from arvex.hub import UIHub
from arvex.phone import ALLOWED_FROM_PHONE, FORWARDED, PhoneDevices, create_phone_app
from arvex.tools import Tier

from .fakes import FakeMic, FakeSynth, FakeTranscriber
from .test_confirm import (  # noqa: F401  (running is a fixture)
    FAST_VAD,
    AskingBrain,
    FakeClock,
    FakeIO,
    Text,
    no_echo_guard,
    running,
    wait_for,
)

ACTION = "Text Dilshan that the build has finished. Shall I go ahead?"


def speech(text):
    return Heard(SPEECH, text)


# --- the confirmer's events ---------------------------------------------------------------------

async def run_with_events(tier, *answers, asked=PLAYED):
    clock, sent = FakeClock(), []
    ok = await SpokenConfirmer(FakeIO(clock, asked, answers), clock, on_event=sent.append)(Text(), {}, tier)
    return ok, sent


async def test_a_question_sends_confirm_then_confirm_done_with_the_same_id():
    ok, [start, end] = await run_with_events(Tier.CONFIRM, speech("yes"))
    assert ok
    assert start["type"] == "confirm" and start["tier"] == "confirm" and start["seconds"] == 10.0
    assert start["action"] == ACTION
    assert end == {"type": "confirm_done", "id": start["id"], "result": "approved"}


@pytest.mark.parametrize(("answers", "asked", "result"), [
    ([Heard(ESCAPE)], PLAYED, "cancelled"),
    ([speech("no")], PLAYED, "cancelled"),
    ([Heard(TYPED, "yes")], PLAYED, "cancelled"),
    ([Heard(ERROR)], PLAYED, "cancelled"),
    ([], PLAYED, "timeout"),
    ([speech("yes, do it")], FAILED, "timeout"),
])
async def test_confirm_done_says_how_it_ended(answers, asked, result):
    ok, [start, end] = await run_with_events(Tier.STRONG, *answers, asked=asked)
    assert not ok and start["tier"] == "strong" and end["result"] == result


async def test_each_question_gets_its_own_id_and_the_id_dies_when_it_ends():
    clock, sent = FakeClock(), []
    confirmer = SpokenConfirmer(FakeIO(clock, PLAYED, [speech("yes"), speech("yes")]), clock, on_event=sent.append)
    assert confirmer.current_id is None
    await confirmer(Text(), {}, Tier.CONFIRM)
    await confirmer(Text(), {}, Tier.CONFIRM)
    ids = [m["id"] for m in sent if m["type"] == "confirm"]
    assert len(set(ids)) == 2 and confirmer.current_id is None


async def test_confirm_done_is_sent_when_the_question_is_cancelled_midway():
    clock, sent = FakeClock(), []

    class Stuck(FakeIO):
        async def ask(self, line):
            await asyncio.Event().wait()

    confirmer = SpokenConfirmer(Stuck(clock), clock, on_event=sent.append)
    task = asyncio.create_task(confirmer(Text(), {}, Tier.CONFIRM))
    await asyncio.sleep(0.01)
    assert confirmer.current_id == sent[0]["id"]
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert [m["type"] for m in sent] == ["confirm", "confirm_done"]
    assert sent[1]["result"] == "cancelled" and confirmer.current_id is None


async def test_a_busy_second_call_sends_nothing():
    clock, sent = FakeClock(), []
    release = asyncio.Event()

    class Slow(FakeIO):
        async def hear(self, timeout):
            await release.wait()
            return speech("yes")

    confirmer = SpokenConfirmer(Slow(clock), clock, on_event=sent.append)
    first = asyncio.create_task(confirmer(Text(), {}, Tier.CONFIRM))
    await asyncio.sleep(0.01)
    assert not await confirmer(Text(), {}, Tier.CONFIRM)
    assert [m["type"] for m in sent] == ["confirm"]
    release.set()
    assert await first


async def test_a_broken_hook_changes_nothing():
    clock = FakeClock()

    def broken(_message):
        raise RuntimeError("boom")

    assert await SpokenConfirmer(FakeIO(clock, PLAYED, [speech("yes")]), clock, on_event=broken)(
        Text(), {}, Tier.CONFIRM)


def test_a_phone_may_deny_but_never_trigger_or_approve():
    assert {"confirm", "confirm_done"} <= FORWARDED
    assert "confirm_deny" in ALLOWED_FROM_PHONE
    assert not {"trigger", "confirm_approve", "listen"} & ALLOWED_FROM_PHONE


# --- through the real assistant and a fake phone ----------------------------------------------------

class Face:
    async def send_json(self, message):
        pass


class Hub(UIHub):
    """A UIHub whose fake browser 'plays' every clip at once."""

    def __init__(self):
        super().__init__()
        self.clients.add(Face())

    async def broadcast(self, message):
        await super().broadcast(message)
        if message["type"] == "speak":
            asyncio.get_running_loop().call_soon(
                lambda: asyncio.ensure_future(self.handle_message({"type": "played", "id": message["id"]})))


@pytest.fixture
async def office(running, tmp_path):  # noqa: F811
    hub = Hub()
    brain = AskingBrain(Tier.CONFIRM)
    assistant = running(Assistant(hub, brain, FakeSynth(), FakeTranscriber([]), FakeMic(),
                                  segmenter_config=FAST_VAD, follow_up_seconds=0))
    brain.confirm = assistant.confirm_tool
    devices = PhoneDevices(tmp_path / "phones.json")
    async with TestClient(TestServer(create_phone_app(hub, devices, face="hologram"))) as client:
        client.token = devices.pair(devices.new_code(), "iPhone")
        client.assistant, client.brain, client.hub = assistant, brain, hub
        await wait_for(lambda: hub.state == "idle")
        yield client


async def open_socket(client):
    ws = await client.ws_connect("/api/ws")
    await ws.send_json({"type": "hello", "token": client.token})
    return ws


async def next_of(ws, kind):
    for _ in range(60):
        message = await ws.receive_json(timeout=2)
        if message["type"] == kind:
            return message
    raise AssertionError(f"no {kind} message")


async def everything(ws):
    seen = []
    while True:
        try:
            seen.append(await ws.receive_json(timeout=0.3))
        except asyncio.TimeoutError:
            return seen


async def test_a_phone_sees_the_question_and_denies_it(office):
    ws = await open_socket(office)
    office.assistant.ask("send it")
    question = await next_of(ws, "confirm")
    assert question["tier"] == "confirm" and question["action"] == ACTION
    await ws.send_json({"type": "confirm_deny", "id": question["id"]})
    done = await next_of(ws, "confirm_done")
    assert done == {"type": "confirm_done", "id": question["id"], "result": "cancelled"}
    await wait_for(lambda: office.hub.state == "idle")
    assert office.brain.ran == []


async def test_a_stale_or_wrong_id_does_nothing(office):
    ws = await open_socket(office)
    office.assistant.ask("send it")
    question = await next_of(ws, "confirm")
    await ws.send_json({"type": "confirm_deny", "id": "wrong"})
    await ws.send_json({"type": "confirm_deny"})
    await asyncio.sleep(0.2)
    assert office.assistant.confirmer.current_id == question["id"]  # still waiting
    office.assistant.stop()  # the PC's Escape
    await next_of(ws, "confirm_done")
    await ws.send_json({"type": "confirm_deny", "id": question["id"]})  # now closed: dead
    await asyncio.sleep(0.2)
    assert office.assistant.events.empty() and office.assistant._confirm_events is None


async def test_a_phone_that_connects_mid_question_gets_it_and_only_then(office):
    office.assistant.ask("send it")
    await wait_for(lambda: office.assistant.confirmer.current_id is not None)
    ws = await open_socket(office)
    question = await next_of(ws, "confirm")
    assert question["id"] == office.assistant.confirmer.current_id
    office.assistant.stop()
    await next_of(ws, "confirm_done")
    later = await open_socket(office)
    assert all(m["type"] != "confirm" for m in await everything(later))


async def test_a_trigger_from_a_phone_does_not_approve(office):
    ws = await open_socket(office)
    office.assistant.ask("send it")
    question = await next_of(ws, "confirm")
    await ws.send_json({"type": "trigger"})
    await asyncio.sleep(0.3)
    assert office.assistant.confirmer.current_id == question["id"] and office.brain.ran == []
    office.assistant.stop()
    assert (await next_of(ws, "confirm_done"))["result"] == "cancelled"
    assert office.brain.ran == []


async def test_confirm_approve_gets_an_error_and_the_question_stays_open(office):
    ws = await open_socket(office)
    office.assistant.ask("send it")
    question = await next_of(ws, "confirm")
    await ws.send_json({"type": "confirm_approve", "id": question["id"]})
    assert (await next_of(ws, "error"))["message"] == "Approve that at the PC for now."
    await asyncio.sleep(0.2)
    assert office.assistant.confirmer.current_id == question["id"] and office.brain.ran == []
    office.assistant.stop()
    await next_of(ws, "confirm_done")


@pytest.mark.parametrize("typed", ["yes", "yes, do it"])
async def test_a_typed_yes_from_a_phone_cancels_and_the_tool_does_not_run(office, typed):
    ws = await open_socket(office)
    office.assistant.ask("send it")
    question = await next_of(ws, "confirm")
    await ws.send_json({"type": "ask", "text": typed})
    done = await next_of(ws, "confirm_done")
    assert done["id"] == question["id"] and done["result"] == "cancelled"
    await asyncio.sleep(0.3)
    assert office.brain.ran == []


async def test_a_voice_clip_saying_yes_cancels_like_a_typed_one(office):
    # A clip is transcribed on the PC and then asked as a remote ask, the same path as typed text.
    ws = await open_socket(office)
    office.assistant.ask("send it")
    question = await next_of(ws, "confirm")
    await office.hub.handle_message({"type": "ask", "text": "yes, do it", "remote": True})
    assert (await next_of(ws, "confirm_done"))["result"] == "cancelled"
    assert question["id"] and office.brain.ran == []


async def test_a_blocked_tool_is_refused_for_a_phone_ask(office):
    office.brain.tier = Tier.BLOCKED
    ws = await open_socket(office)
    await ws.send_json({"type": "ask", "text": "send it"})
    seen = []
    for _ in range(60):
        message = await ws.receive_json(timeout=2)
        seen.append(message)
        if message["type"] == "transcript" and message["role"] == "assistant" and "Left it" in message["text"]:
            break
    else:
        raise AssertionError("no refusal")
    assert office.brain.ran == [] and all(m["type"] != "confirm" for m in seen)

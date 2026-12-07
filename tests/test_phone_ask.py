"""POST /api/ask: the Siri Shortcut's whole-turn question, phone actions and the yes for a text or call (#191)."""

import asyncio
import logging

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex import phone as phone_module
from arvex.assistant import Assistant
from arvex.contacts import ContactBook
from arvex.hub import UIHub
from arvex.phone import HOLD_SECONDS, PhoneDevices, create_phone_app
from arvex.phone_actions import ACTION_FIELDS, clean_action, read_back
from arvex.skills import SkillContext
from arvex.skills.phone_tasks import ONLY_SHORTCUT, PhoneActionTool, PhoneTasksSkill
from arvex.tools import Tier, ToolContext, bump

from .fakes import FakeMic, FakeSynth, FakeTranscriber
from .test_confirm import FAST_VAD, running, wait_for  # noqa: F401  (running is a fixture)


class PhoneBrain:
    """Answers each prompt from a script: (reply words, actions to propose through the real tool)."""

    def __init__(self, ctx: SkillContext, book: ContactBook) -> None:
        self.script: dict[str, tuple[str, list[dict]]] = {}
        self.prompts: list[str] = []
        self.briefs: list[bool] = []
        self.results: list[str] = []
        self.error: Exception | None = None
        self.hang = asyncio.Event()
        self.hung = False
        self.tool = PhoneActionTool(ctx, book)

    def reset(self) -> None:
        pass

    async def reply(self, text, brief=False, **_kw):
        self.prompts.append(text)
        self.briefs.append(brief)
        if self.error:
            raise self.error
        if self.hung:
            await self.hang.wait()
        words, actions = self.script.get(text, ("Certainly.", []))
        for action in actions:
            result = await self.tool.run(action, ToolContext())
            self.results.append(result.text)
        yield words + " "


@pytest.fixture
async def office(running, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(phone_module, "ASK_GAP", 0.05)  # the real gap is a second per phone
    hub = UIHub()
    ctx = SkillContext(hub=hub)
    contacts = tmp_path / "contacts.toml"  # not written: no contacts file unless a test writes one
    brain = PhoneBrain(ctx, ContactBook(contacts))
    synth = FakeSynth()
    assistant = running(Assistant(hub, brain, synth, FakeTranscriber([]), FakeMic(),
                                  segmenter_config=FAST_VAD, follow_up_seconds=0, skill_context=ctx))
    clock = type("Clock", (), {"now": 1000.0, "__call__": lambda self: self.now})()
    devices = PhoneDevices(tmp_path / "phones.json", clock=clock)
    async with TestClient(TestServer(create_phone_app(hub, devices, face="hologram"))) as client:
        client.token = devices.pair(devices.new_code(), "iPhone")
        client.other_token = devices.pair(devices.new_code(), "iPad")
        client.assistant, client.brain, client.hub, client.synth = assistant, brain, hub, synth
        client.devices, client.clock, client.contacts = devices, clock, contacts
        await wait_for(lambda: hub.state == "idle")
        yield client


async def ask(client, text, token=None, **kw):
    token = client.token if token is None else token
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    response = await client.post("/api/ask", json={"text": text}, headers=headers, **kw)
    return response, await response.json() if response.content_type == "application/json" else None


async def next_ask(client, text, token=None):
    await asyncio.sleep(phone_module.ASK_GAP + 0.05)  # one ask a second per phone
    return await ask(client, text, token)


# --- the happy paths -------------------------------------------------------------------

async def test_a_plain_question_gets_a_reply_and_no_actions(office):
    response, body = await ask(office, "what is the capital of France")
    assert response.status == 200
    assert body == {"reply": "Certainly.", "actions": []}
    assert office.brain.briefs == [True]  # the "keep it short" hint
    assert office.synth.texts == []  # nobody is at the PC: no voice, no follow-up listening
    await wait_for(lambda: office.hub.state == "idle")


@pytest.mark.parametrize("action", [
    {"kind": "reminder", "text": "call the bank", "when": "at 5 pm"},
    {"kind": "alarm", "when": "7 am"},
    {"kind": "open_app", "app": "Maps"},
])
async def test_reminder_alarm_and_open_app_come_back_at_once(office, action):
    office.brain.script["do it"] = ("Done for you.", [action])
    response, body = await ask(office, "do it")
    assert response.status == 200
    assert body == {"reply": "Done for you.", "actions": [action]}


@pytest.mark.parametrize("action", [
    {"kind": "message", "to": "Mum", "text": "On my way"},
    {"kind": "call", "to": "Mum", "via": "phone"},
])
async def test_a_message_or_call_is_read_back_then_released_by_a_yes(office, action):
    office.brain.script["go"] = ("Sure, texting.", [action])
    response, body = await ask(office, "go")
    assert response.status == 200 and body["actions"] == []
    assert body["reply"] == read_back(action) and "Mum" in body["reply"]
    response, body = await next_ask(office, "Yes")
    assert body == {"reply": "Done.", "actions": [action]}
    assert office.brain.prompts == ["go"]  # the yes never reached Claude
    response, body = await next_ask(office, "yes")  # never retried: this is a new, plain ask
    assert body["actions"] == []


# --- an unconfirmed message never gets out ---------------------------------------------

async def hold_a_message(office):
    action = {"kind": "message", "to": "Mum", "text": "On my way"}
    office.brain.script["go"] = ("Sure.", [action])
    _, body = await ask(office, "go")
    assert body["actions"] == []


@pytest.mark.parametrize("answer", ["no", "No, don't", "maybe", "what's the weather", "yes and tell her I'm late"])
async def test_any_answer_but_a_clear_yes_cancels_it(office, answer):
    await hold_a_message(office)
    _, body = await next_ask(office, answer)
    assert body["actions"] == []
    _, body = await next_ask(office, "yes")  # too late: it was cancelled
    assert body["actions"] == []
    assert office.brain.prompts == ["go", "yes"]


async def test_a_yes_after_sixty_seconds_is_too_late(office):
    await hold_a_message(office)
    office.clock.now += HOLD_SECONDS + 1
    _, body = await next_ask(office, "yes")
    assert body["actions"] == [] and body["reply"]
    assert office.brain.prompts == ["go"]


async def test_a_yes_from_another_paired_phone_does_not_release_it(office):
    await hold_a_message(office)
    _, body = await next_ask(office, "yes", token=office.other_token)
    assert body["actions"] == []
    _, body = await next_ask(office, "yes")  # the other phone's ask already cancelled the hold
    assert body["actions"] == []


async def test_the_hold_goes_when_the_phones_are_forgotten_or_the_kill_switch_is_used(office):
    await hold_a_message(office)
    await office.hub.set_paused(True)
    _, body = await next_ask(office, "yes")
    assert body["actions"] == []
    await hold_a_message(office)
    office.devices.forget_all()
    token = office.devices.pair(office.devices.new_code(), "new")
    _, body = await next_ask(office, "yes", token=token)
    assert body["actions"] == []


async def test_only_the_first_text_or_call_of_a_turn_is_held(office):
    first = {"kind": "message", "to": "Mum", "text": "On my way"}
    second = {"kind": "call", "to": "Dad"}
    office.brain.script["go"] = ("Sure.", [first, second, {"kind": "alarm", "when": "7"}])
    _, body = await ask(office, "go")
    assert body["actions"] == [{"kind": "alarm", "when": "7"}]  # the alarm is not people-facing
    assert body["reply"] == read_back(first)
    _, body = await next_ask(office, "yes")
    assert body["actions"] == [first]


# --- allow-list and caps ----------------------------------------------------------------

def test_unknown_kinds_extra_fields_and_missing_fields_are_dropped():
    assert clean_action({"kind": "shell", "text": "rm -rf /"}) is None
    assert clean_action({"kind": "alarm"}) is None
    assert clean_action({"kind": "alarm", "when": 7}) is None
    assert clean_action("alarm") is None
    assert clean_action({"kind": "alarm", "when": "7", "to": "x", "extra": 1}) == {"kind": "alarm", "when": "7"}
    assert set(ACTION_FIELDS) == {"message", "call", "reminder", "alarm", "open_app", "directions", "focus", "event",
                                 "timer"}


def test_fields_are_trimmed_and_stripped_of_control_characters():
    action = clean_action({"kind": "message", "to": "M" * 500, "text": "hi\n\x00there‮ " + "x" * 999})
    assert len(action["to"]) == 60 and len(action["text"]) == 300
    assert action["text"].startswith("hi there")
    assert not any(ch in action["text"] for ch in "\n\x00‮")


async def test_an_oversized_or_unknown_action_from_the_brain_is_cleaned_before_it_leaves(office):
    office.brain.script["go"] = ("Ok.", [{"kind": "open_app", "app": "A" * 400}, {"kind": "format_c"}])
    _, body = await ask(office, "go")
    assert body["actions"] == [{"kind": "open_app", "app": "A" * 40}]
    assert office.brain.results[1] == "I can't do that on the phone."


# --- who may ask --------------------------------------------------------------------------

@pytest.mark.parametrize("token", ["", "wrong-token"])
async def test_a_missing_wrong_or_unpaired_token_is_refused_and_claude_is_not_called(office, token):
    response, _ = await ask(office, "hello", token=token or "")
    assert response.status == 401
    assert office.brain.prompts == []
    stranger = await office.post("/api/ask", json={"text": "hello"}, headers={"Authorization": "Basic abc"})
    assert stranger.status == 401 and office.brain.prompts == []


@pytest.mark.parametrize("payload", [{"text": ""}, {"text": "   "}, {"text": "x" * 2001}, {"text": 5}, {}, [1]])
async def test_an_empty_or_too_long_text_is_a_400(office, payload):
    response = await office.post("/api/ask", json=payload, headers={"Authorization": f"Bearer {office.token}"})
    assert response.status == 400 and office.brain.prompts == []


async def test_not_json_is_a_400(office):
    response = await office.post("/api/ask", data="hello", headers={"Authorization": f"Bearer {office.token}"})
    assert response.status == 400


async def test_resume_tools_is_refused_like_voice(office):
    response, body = await ask(office, "resume tools")
    assert response.status == 403 and body["actions"] == [] and "at the PC" in body["reply"]
    assert office.brain.prompts == []


async def test_the_token_is_never_logged_or_returned(office, caplog):
    caplog.set_level(logging.DEBUG)
    office.brain.script["go"] = ("Sure.", [{"kind": "message", "to": "Mum", "text": "secret words"}])
    response, body = await ask(office, "go")
    _, body2 = await next_ask(office, "yes")
    assert office.token not in str(body) + str(body2) + dict(response.headers).__str__()
    assert office.token not in caplog.text and office.other_token not in caplog.text
    assert "secret words" not in caplog.text and "Mum" not in caplog.text


# --- turns: timeouts, errors, busy, and no leaks between turns -----------------------------------

async def test_a_turn_that_never_finishes_is_a_504_with_words_and_frees_the_phone(office, monkeypatch):
    monkeypatch.setattr(phone_module, "ASK_TIMEOUT", 0.2)
    office.brain.hung = True
    response, body = await ask(office, "slow one")
    assert response.status == 504 and body["actions"] == [] and body["reply"]
    assert not office.hub.turns._open
    office.brain.hang.set()
    office.brain.hung = False
    await wait_for(lambda: office.hub.state == "idle")


async def test_a_failing_brain_still_answers_in_words(office):
    office.brain.error = RuntimeError("boom")
    response, body = await ask(office, "hello")
    assert response.status == 200 and body["reply"] and body["actions"] == []
    assert not office.hub.turns._open


async def test_one_ask_at_a_time_and_a_rapid_second_one_is_busy(office, monkeypatch):
    monkeypatch.setattr(phone_module, "ASK_GAP", 30.0)
    office.brain.hung = True
    first = asyncio.create_task(ask(office, "first"))
    await wait_for(lambda: office.brain.prompts == ["first"])
    response, body = await ask(office, "second", token=office.other_token)
    assert response.status == 409 and body["actions"] == [] and body["reply"]
    office.brain.hang.set()
    assert (await first)[0].status == 200
    response, _ = await ask(office, "third")  # same phone, less than a second later
    assert response.status == 409
    assert office.brain.prompts == ["first"]


async def test_an_ask_is_refused_while_the_pc_waits_for_a_confirmation(office):
    await office.hub.broadcast({"type": "confirm", "id": "c1", "tier": "confirm", "action": "x", "seconds": 10})
    response, body = await ask(office, "yes")  # a phone can never answer the PC's question
    assert response.status == 409 and body["actions"] == []
    assert office.brain.prompts == []
    await office.hub.broadcast({"type": "confirm_done", "id": "c1", "result": "cancelled"})


async def test_a_turn_from_the_pc_or_the_face_cannot_collect_actions(office):
    action = {"kind": "alarm", "when": "7"}
    office.brain.script["typed"] = ("Ok.", [action])
    office.assistant.ask("typed")  # the PC keyboard
    await wait_for(lambda: office.brain.results == [ONLY_SHORTCUT])
    await wait_for(lambda: office.hub.state == "idle")
    # An open turn id on a message that is not the phone server's own (not remote) is just a plain ask.
    turn, future = office.hub.turns.open()
    office.brain.script["face"] = ("Ok.", [action])
    await office.hub.handle_message({"type": "ask", "text": "face", "turn": turn})
    await wait_for(lambda: len(office.brain.results) == 2)
    assert office.brain.results[1] == ONLY_SHORTCUT and not future.done()
    office.hub.turns.drop(turn)
    assert phone_module._from_phone({"type": "ask", "text": "x", "turn": turn, "brief": True}) == {
        "type": "ask", "text": "x", "remote": True}  # the phone's socket can never name a turn


# --- the tool ------------------------------------------------------------------------------

def test_the_skill_is_off_unless_the_phone_is_on(monkeypatch):
    monkeypatch.delenv("ARVEX_PHONE", raising=False)
    skill = PhoneTasksSkill()
    assert skill.setup(SkillContext()) is False
    monkeypatch.setenv("ARVEX_PHONE", "on")
    assert skill.setup(SkillContext()) is True
    assert [t.name for t in skill.tools()] == ["phone_action"]


def test_the_tool_only_proposes_and_a_tainted_turn_needs_a_spoken_yes():
    tool = PhoneActionTool(SkillContext())
    assert tool.tier is Tier.SAFE and tool.untrusted is False
    assert bump(tool.tier_for({})) is Tier.CONFIRM  # after outside text was read; a phone can't answer that


async def test_the_tool_collects_nothing_without_a_turn():
    tool = PhoneActionTool(SkillContext(hub=UIHub(), assistant=type("A", (), {"current_turn": ""})()))
    result = await tool.run({"kind": "alarm", "when": "7"}, ToolContext())
    assert result.text == ONLY_SHORTCUT and not result.ok

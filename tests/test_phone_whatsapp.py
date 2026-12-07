"""WhatsApp messages through the Siri Shortcut (#18): the same held, read-back message, with via=whatsapp."""

from pathlib import Path

import pytest

from arvex.phone_actions import MESSAGE_VIA, clean_action, read_back
from arvex.skills.phone_tasks import PhoneActionTool

from .test_confirm import running  # noqa: F401  (a fixture office needs)
from .test_phone_ask import office  # noqa: F401  (a fixture)
from .test_shortcut_recipe import RECIPE, run_shortcut


def test_a_whatsapp_message_keeps_its_route_and_says_so():
    action = clean_action({"kind": "message", "to": "Sam", "text": "On my way", "via": "WhatsApp"})
    assert action == {"kind": "message", "to": "Sam", "text": "On my way", "via": "whatsapp"}
    assert read_back(action) == 'WhatsApp Sam: "On my way". Send it?'


def test_a_plain_text_has_no_route_as_before():
    for via in (None, "messages", "facetime", "telegram", ""):
        raw = {"kind": "message", "to": "Mum", "text": "hi"} | ({"via": via} if via is not None else {})
        assert clean_action(raw) == {"kind": "message", "to": "Mum", "text": "hi"}, via
    assert read_back({"kind": "message", "to": "Mum", "text": "hi"}) == 'Text Mum: "hi". Send it?'


def test_whatsapp_never_becomes_a_call_route():
    assert clean_action({"kind": "call", "to": "Sam", "via": "whatsapp"})["via"] == "phone"


def test_the_tool_offers_whatsapp_for_messages():
    schema = PhoneActionTool.input_schema["properties"]["via"]
    assert set(MESSAGE_VIA) <= set(schema["enum"]) and "whatsapp" in PhoneActionTool.description


def test_the_shortcut_steps_branch_on_whatsapp():

    steps = (Path(__file__).resolve().parents[1] / "shortcuts" / "README.md").read_text(encoding="utf-8")
    assert "Send Message via WhatsApp" in steps and "`via` is `whatsapp`" in steps


@pytest.mark.parametrize(("via", "sends"), [("whatsapp", "Send Message via WhatsApp"), ("messages", "Send Message"),
                                           (None, "Send Message")])
async def test_a_whatsapp_message_is_read_back_then_sent_by_whatsapp_only_after_yes(office, via, sends):  # noqa: F811
    message = RECIPE["actions"]["message"]
    assert sorted(message["do_by_via"]) == sorted(MESSAGE_VIA) and message["do_by_via"]["messages"] == message["do"]
    action = {"kind": "message", "to": "Sam", "text": "Running late", **({"via": via} if via else {})}
    office.brain.script["message Sam running late"] = ("Sure.", [action])
    status, done = await run_shortcut(office, "message Sam running late", office.token)
    assert status == 200 and len(done) == 1 and done[0][1].endswith("Send it?")  # held: nothing sent yet
    assert done[0][1].startswith("WhatsApp Sam") == (via == "whatsapp")  # the read-back names the channel
    status, done = await run_shortcut(office, "yes", office.token)
    assert (status, done) == (200, [("speak", "Done."), (sends, {"to": "Sam", "text": "Running late"})])

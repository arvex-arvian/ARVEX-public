"""'Call Sam' through the Siri Shortcut (#121): the contact lookup, FaceTime or phone, and the number kept from Claude.

Played against the real /api/ask with a fake brain (test_phone_ask.py) and a temporary contacts file. No phone,
microphone or API key.
"""
# ruff: noqa: F811  (every test takes the imported `office` fixture by name)

import logging

import pytest

from arvex.phone_actions import clean_action, read_back
from arvex.skills import SkillContext
from arvex.skills.phone_tasks import ONLY_SHORTCUT, PhoneActionTool, bad_number

from .test_confirm import running  # noqa: F401  (a fixture)
from .test_phone_ask import ask, next_ask, office  # noqa: F401  (office is a fixture)

MUM, SAM_LEE, SAM_PERERA = "+94 77 000 1111", "+1 (555) 010-0100", "+1 555 0101"
CONTACTS = f"""
[[contacts]]
name = "Amma"
phone = "{MUM}"
aliases = ["Mum"]

[[contacts]]
name = "Sam Lee"
phone = "{SAM_LEE}"
aliases = ["Sam"]

[[contacts]]
name = "Sam Perera"
phone = "{SAM_PERERA}"
aliases = ["Sam"]

[[contacts]]
name = "Priya"
email = "priya@example.invalid"

[[contacts]]
name = "Rex"
phone = "ask at the desk"
"""
NUMBERS = (MUM, SAM_LEE, SAM_PERERA, "0100", "0101", "1111")


def write_contacts(office, text=CONTACTS):
    office.contacts.write_text(text, encoding="utf-8")


async def propose(office, args, said="call them"):
    """One Shortcut ask whose turn proposes `args`: (the /api/ask body, what the tool told Claude)."""
    office.brain.script[said] = ("Calling.", [args])
    _, body = await ask(office, said)
    return body, office.brain.results[-1]


def leaked(*texts):
    return [n for n in NUMBERS for text in texts if n in text]


# --- one match --------------------------------------------------------------------------------

@pytest.mark.parametrize("said", ["Mum", "mum", "  MUM ", "Amma", "amma"])
async def test_one_match_by_name_or_alias_in_any_case_rings_that_contact_after_a_yes(office, said, caplog):
    caplog.set_level(logging.DEBUG)
    write_contacts(office)
    body, result = await propose(office, {"kind": "call", "to": said})
    assert body == {"reply": "Call Amma. Go ahead?", "actions": []}  # held: named, never numbered
    assert result and not leaked(result, str(body), caplog.text)
    _, body = await next_ask(office, "yes")
    assert body == {"reply": "Done.", "actions": [{"kind": "call", "to": "Amma", "number": MUM, "via": "phone"}]}
    assert not leaked(caplog.text)
    assert office.brain.prompts == ["call them"]  # the yes never reached Claude


async def test_facetime_is_read_back_as_facetime_and_sent_with_via_facetime(office):
    write_contacts(office)
    body, _ = await propose(office, {"kind": "call", "to": "Sam Lee", "via": "facetime"})
    assert body == {"reply": "FaceTime Sam Lee. Go ahead?", "actions": []}
    _, body = await next_ask(office, "yes")
    assert body["actions"] == [{"kind": "call", "to": "Sam Lee", "number": SAM_LEE, "via": "facetime"}]


@pytest.mark.parametrize("via", [None, "", "skype", "sms", 3])
async def test_via_defaults_to_phone_and_any_other_value_is_dropped(office, via):
    write_contacts(office)
    args = {"kind": "call", "to": "Mum"} | ({} if via is None else {"via": via})
    body, _ = await propose(office, args)
    assert body["reply"] == "Call Amma. Go ahead?"
    _, body = await next_ask(office, "yes")
    assert body["actions"][0]["via"] == "phone"


async def test_a_number_from_claude_is_dropped_and_the_contacts_number_is_used(office):
    write_contacts(office)
    await propose(office, {"kind": "call", "to": "Mum", "number": "+44 999 999 999"})
    _, body = await next_ask(office, "yes")
    assert body["actions"][0]["number"] == MUM


# --- nothing is collected when ARVEX can't tell who -------------------------------------------

@pytest.mark.parametrize(("who", "said"), [
    ("Sam", "Which Sam do you mean, Sam Lee or Sam Perera?"),
    ("Bob", "I don't have a Bob in your contacts."),
    ("Priya", "I don't have a number for Priya."),
    ("Rex", bad_number("Rex")),
])
async def test_two_matches_an_unknown_name_or_no_number_collect_nothing(office, who, said, caplog):
    caplog.set_level(logging.DEBUG)
    write_contacts(office)
    body, result = await propose(office, {"kind": "call", "to": who})
    assert result == said
    assert body == {"reply": "Calling.", "actions": []}  # Claude's words; nothing held, nothing to release
    _, body = await next_ask(office, "yes")
    assert body["actions"] == []
    assert not leaked(caplog.text)


# --- no contacts: as before #121 ---------------------------------------------------------------

@pytest.mark.parametrize("text", [None, "", "# nobody yet\n"])
async def test_with_no_or_an_empty_contacts_file_the_name_goes_as_said_without_a_number(office, text):
    if text is not None:
        write_contacts(office, text)
    body, _ = await propose(office, {"kind": "call", "to": "Mum", "via": "facetime", "number": "+44 999"})
    assert body["reply"] == "FaceTime Mum. Go ahead?"
    _, body = await next_ask(office, "yes")
    assert body["actions"] == [{"kind": "call", "to": "Mum", "via": "facetime"}]


async def test_an_edited_contacts_file_counts_on_the_next_call(office):
    body, _ = await propose(office, {"kind": "call", "to": "Mum"})
    assert body["reply"] == "Call Mum. Go ahead?"
    await next_ask(office, "no")
    write_contacts(office)
    office.brain.script["again"] = ("Calling.", [{"kind": "call", "to": "Mum"}])
    _, body = await next_ask(office, "again")
    assert body["reply"] == "Call Amma. Go ahead?"


async def test_outside_a_shortcut_turn_a_call_is_refused_before_any_lookup():
    class Book:
        def load(self):
            raise AssertionError("looked up")

    hub = type("Hub", (), {"turns": type("T", (), {"is_open": staticmethod(lambda turn: False)})()})()
    tool = PhoneActionTool(SkillContext(hub=hub), Book())
    result = await tool.run({"kind": "call", "to": "Mum"}, None)
    assert result.text == ONLY_SHORTCUT and not result.ok


# --- the allow-list ----------------------------------------------------------------------------

def test_a_call_keeps_only_a_plain_capped_number_and_a_known_via():
    assert clean_action({"kind": "call", "to": "Sam"}) == {"kind": "call", "to": "Sam", "via": "phone"}
    assert clean_action({"kind": "call", "to": "Sam", "via": "FaceTime", "number": " +1 (555) 010-0100 "}) == {
        "kind": "call", "to": "Sam", "via": "facetime", "number": "+1 (555) 010-0100"}
    for number in ["1" * 33, "tel:+15550100", "+1 555 0100; rm", "12", "+", 5551234]:
        assert "number" not in clean_action({"kind": "call", "to": "Sam", "number": number}), number
    assert clean_action({"kind": "call", "to": "Sam", "via": "x" * 400})["via"] == "phone"
    assert clean_action({"kind": "call", "number": "+1 555 0100"}) is None  # `to` is still required
    assert "via" not in clean_action({"kind": "message", "to": "Sam", "text": "hi", "via": "facetime"})
    assert "number" not in clean_action({"kind": "message", "to": "Sam", "text": "hi", "number": "+1 555 0100"})


def test_the_read_back_names_the_person_never_the_number():
    action = {"kind": "call", "to": "Amma", "number": MUM, "via": "phone"}
    assert read_back(action) == "Call Amma. Go ahead?"
    assert read_back({**action, "via": "facetime"}) == "FaceTime Amma. Go ahead?"

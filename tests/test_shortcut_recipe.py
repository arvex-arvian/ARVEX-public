"""shortcuts/arvex.json, the "Hey Siri, ARVEX" Shortcut (#116), checked against the real /api/ask.

The recipe is played here the way the Shortcut runs it: the same request, then speak `reply` and act on
`actions`. No phone, microphone or API key: the phone server runs against a fake brain (test_phone_ask.py).
"""

import asyncio
import json
import re
from pathlib import Path

import pytest

from arvex import phone as phone_module
from arvex.hub import UIHub
from arvex.phone import TOKEN_HEADER, PhoneDevices, create_phone_app
from arvex.phone_actions import ACTION_FIELDS, CALL_VIA, OPTIONAL_FIELDS, read_back
from arvex.skills.phone_tasks import PROPOSED

from .test_confirm import running, wait_for  # noqa: F401  (running is a fixture)
from .test_phone_ask import office  # noqa: F401  (a fixture)

ROOT = Path(__file__).resolve().parent.parent
RECIPE = json.loads((ROOT / "shortcuts" / "arvex.json").read_text(encoding="utf-8"))
README = (ROOT / "shortcuts" / "README.md").read_text(encoding="utf-8")


def contract_problems(recipe: dict, action_fields: dict[str, dict[str, int]],
                      optional_fields: dict[str, dict[str, int]] = OPTIONAL_FIELDS) -> list[str]:
    """What in the recipe's actions doesn't match ACTION_FIELDS and OPTIONAL_FIELDS: kinds and field names."""
    problems = []
    for kind in sorted(set(action_fields) ^ set(recipe["actions"])):
        problems.append(f"kind {kind!r} is only in {'the recipe' if kind in recipe['actions'] else 'ACTION_FIELDS'}")
    for kind in sorted(set(action_fields) & set(recipe["actions"])):
        step = recipe["actions"][kind]
        if sorted(step["fields"]) != sorted(action_fields[kind]):
            problems.append(f"fields of {kind!r} differ")
        if sorted(step.get("optional", [])) != sorted(optional_fields.get(kind, {})):
            problems.append(f"optional fields of {kind!r} differ")
    return problems


def shortcut_does(step: dict, action: dict) -> tuple[str, dict]:
    """One If of step 8: the Shortcut action it runs and what it gives it."""
    do = step.get("do_by_via", {}).get(action.get("via"), step["do"])  # FaceTime or Call; WhatsApp or Messages
    if "dial" in step:  # a call: the first of number, to that has a value
        who = next(action[name] for name in step["dial"] if action.get(name))
        return do, {"to": who}
    given = [*step["fields"], *(f for f in step.get("optional", []) if f != "via" or "do_by_via" not in step)]
    return do, {field: action[field] for field in given if field in action}


async def run_shortcut(client, text: str, token: str | None, soon: bool = False) -> tuple[int, list]:
    """Play the recipe once: its request, then what the Shortcut would speak and do, in order.

    Like the real Shortcut it never sees the status code, only the answer's body. `soon`: don't wait out
    the gap between one phone's asks.
    """
    if not soon:
        await asyncio.sleep(phone_module.ASK_GAP + 0.05)
    request = RECIPE["request"]
    headers = {name: value.format(token=token) for name, value in request["headers"].items()} if token else {}
    body = {field: text for field in request["fields"]}
    response = await client.request(request["method"], request["path"], json=body, headers=headers)
    answer = await response.json() if response.content_type == "application/json" else {}
    if not answer.get("reply"):
        return response.status, [("speak", RECIPE["no_reply"])]
    done: list[tuple[str, object]] = [("speak", answer["reply"])]
    for action in answer.get("actions") or []:
        step = RECIPE["actions"].get(action.get("kind"))
        if step is not None:  # no If matches an unknown kind, so the Shortcut skips it
            done.append(shortcut_does(step, action))
    return response.status, done


# --- the recipe matches the PC ----------------------------------------------------------------

def test_the_recipe_has_exactly_the_kinds_and_fields_of_action_fields():
    assert contract_problems(RECIPE, ACTION_FIELDS) == []


def test_a_new_kind_or_field_without_a_recipe_update_is_caught():
    added = {**ACTION_FIELDS, "note": {"text": 100}}
    assert contract_problems(RECIPE, added) == ["kind 'note' is only in ACTION_FIELDS"]
    renamed = {**ACTION_FIELDS, "alarm": {"time": 40}}
    assert contract_problems(RECIPE, renamed) == ["fields of 'alarm' differ"]
    fewer = {k: v for k, v in ACTION_FIELDS.items() if k != "call"}
    assert contract_problems(RECIPE, fewer) == ["kind 'call' is only in the recipe"]


def test_a_new_optional_field_without_a_recipe_update_is_caught():
    assert contract_problems(RECIPE, ACTION_FIELDS, {**OPTIONAL_FIELDS, "alarm": {"label": 20}}) == [
        "optional fields of 'alarm' differ"]
    assert contract_problems(RECIPE, ACTION_FIELDS, {}) == [
        "optional fields of 'call' differ", "optional fields of 'directions' differ",
        "optional fields of 'event' differ", "optional fields of 'message' differ", "optional fields of 'timer' differ"]


def test_a_call_dials_the_number_first_and_picks_facetime_or_call_by_via():
    call = RECIPE["actions"]["call"]
    assert call["dial"] == ["number", "to"]
    assert sorted(call["do_by_via"]) == sorted(CALL_VIA) and call["do_by_via"]["phone"] == call["do"] == "Call"
    assert shortcut_does(call, {"kind": "call", "to": "Amma", "number": "+94 77", "via": "facetime"}) == (
        "FaceTime", {"to": "+94 77"})
    assert shortcut_does(call, {"kind": "call", "to": "Mum", "via": "phone"}) == ("Call", {"to": "Mum"})


def test_the_request_is_the_one_api_ask_takes(tmp_path):
    request = RECIPE["request"]
    app = create_phone_app(UIHub(), PhoneDevices(tmp_path / "phones.json"))
    routes = {(route.method, route.resource.canonical) for route in app.router.routes()}
    assert (request["method"], request["path"]) in routes
    assert request["url"] == "{address}" + request["path"]
    assert request["headers"] == {TOKEN_HEADER: "Bearer {token}"}
    assert list(request["fields"]) == ["text"]
    assert RECIPE["response_keys"] == ["reply", "actions"]
    assert {q["variable"] for q in RECIPE["import_questions"]} == {"address", "token"}


def test_the_readme_lists_the_same_steps_and_kinds_in_order():
    steps = re.findall(r"^\d+\. \*\*(.+?)\*\*", README, flags=re.M)
    assert steps == [step["action"] for step in RECIPE["steps"]]
    assert re.findall(r"^   - `(\w+)`:", README, flags=re.M) == list(RECIPE["actions"])


def test_the_recipe_holds_no_token_and_no_pc_address():
    def strings(value):
        if isinstance(value, dict):
            for item in value.values():
                yield from strings(item)
        elif isinstance(value, list):
            for item in value:
                yield from strings(item)
        elif isinstance(value, str):
            yield value

    for text in [*strings(RECIPE), README]:
        assert not re.search(r"[A-Za-z0-9_-]{24,}", text), text  # a pairing token is 43 such characters
        assert not re.search(r"https?://[\w-]+\.[\w.-]*ts\.net", text), text  # only "https://...ts.net"
    assert RECIPE["share_link"].startswith("TODO(Dilshan)")


# --- played against /api/ask -------------------------------------------------------------------

async def test_a_plain_question_is_spoken_and_nothing_else_happens(office):  # noqa: F811
    status, done = await run_shortcut(office, "what is the capital of France", office.token)
    assert (status, done) == (200, [("speak", "Certainly.")])


async def test_a_reminder_is_spoken_then_added(office):  # noqa: F811
    office.brain.script["remind me to call the bank at 5"] = (
        "I'll remind you.", [{"kind": "reminder", "text": "call the bank", "when": "5 pm"}])
    status, done = await run_shortcut(office, "remind me to call the bank at 5", office.token)
    assert status == 200
    assert done == [("speak", "I'll remind you."), ("Add New Reminder", {"text": "call the bank", "when": "5 pm"})]


@pytest.mark.parametrize(("said", "actions", "does"), [
    ("navigate home", [{"kind": "directions", "to": "home"}], ("Show Directions", {"to": "home"})),
    ("walk me to the office", [{"kind": "directions", "to": "the office", "mode": "Walking"}],
     ("Show Directions", {"to": "the office", "mode": "walking"})),
    ("turn on do not disturb", [{"kind": "focus", "state": "on"}], ("Set Focus", {"state": "on"})),
    ("turn it off", [{"kind": "focus", "state": "OFF"}], ("Set Focus", {"state": "off"})),
    ("open Spotify", [{"kind": "open_app", "app": "Spotify"}], ("Open App", {"app": "Spotify"})),
])
async def test_directions_focus_and_open_app_are_spoken_then_done_at_once(office, said, actions, does):  # noqa: F811
    office.brain.script[said] = ("Done.", actions)
    status, done = await run_shortcut(office, said, office.token)
    assert (status, done) == (200, [("speak", "Done."), does])
    assert office.brain.results == [PROPOSED]  # no yes needed


@pytest.mark.parametrize(("said", "action", "does", "line"), [
    ("set a pasta timer for 8 minutes", {"kind": "timer", "duration": "8 minutes", "label": "pasta"},
     ("Start Timer", {"duration": "480", "label": "pasta"}), "Timer set. 8 minutes."),
    ("set a timer for 10 minutes", {"kind": "timer", "duration": "10 minutes"},
     ("Start Timer", {"duration": "600"}), "Timer set. 10 minutes."),
])
async def test_a_timer_is_spoken_then_started_in_seconds(office, said, action, does, line):  # noqa: F811
    assert RECIPE["actions"]["timer"]["unit"] == "seconds"
    office.brain.script[said] = ("Timer set.", [action])
    status, done = await run_shortcut(office, said, office.token)
    assert (status, done) == (200, [("speak", "Timer set."), does])
    assert office.brain.results == [line]  # no yes needed


async def test_a_timer_with_a_bad_length_starts_nothing(office):  # noqa: F811
    office.brain.script["set a timer for 25 hours"] = ("Ok.", [{"kind": "timer", "duration": "25 hours"}])
    status, done = await run_shortcut(office, "set a timer for 25 hours", office.token)
    assert (status, done) == (200, [("speak", "Ok.")])


async def test_a_text_is_read_back_then_sent_only_after_yes(office):  # noqa: F811
    action = {"kind": "message", "to": "Mum", "text": "On my way"}
    office.brain.script["text Mum on my way"] = ("Sure.", [action])
    status, done = await run_shortcut(office, "text Mum on my way", office.token)
    assert (status, done) == (200, [("speak", read_back(action))])  # held: no message action yet
    status, done = await run_shortcut(office, "yes", office.token)
    assert (status, done) == (200, [("speak", "Done."), ("Send Message", {"to": "Mum", "text": "On my way"})])


@pytest.mark.parametrize(("contacts", "via", "rings"), [
    ('[[contacts]]\nname = "Amma"\nphone = "+94 77 000 1111"\naliases = ["Mum"]\n', "phone",
     ("Call", {"to": "+94 77 000 1111"})),
    ('[[contacts]]\nname = "Amma"\nphone = "+94 77 000 1111"\naliases = ["Mum"]\n', "facetime",
     ("FaceTime", {"to": "+94 77 000 1111"})),
    (None, "facetime", ("FaceTime", {"to": "Mum"})),  # no contacts file: iOS finds the name
])
async def test_a_call_is_read_back_then_rung_only_after_yes(office, contacts, via, rings):  # noqa: F811
    if contacts is not None:
        office.contacts.write_text(contacts, encoding="utf-8")
    office.brain.script["call Mum"] = ("Sure.", [{"kind": "call", "to": "Mum", "via": via}])
    status, done = await run_shortcut(office, "call Mum", office.token)
    assert status == 200 and len(done) == 1 and done[0][1].endswith("Go ahead?")  # held: no call yet
    status, done = await run_shortcut(office, "yes", office.token)
    assert (status, done) == (200, [("speak", "Done."), rings])


@pytest.mark.parametrize("token", [None, "wrong-token"])
async def test_without_a_good_token_it_says_so_and_does_nothing(office, token):  # noqa: F811
    status, done = await run_shortcut(office, "hello", token)
    assert (status, done) == (401, [("speak", RECIPE["no_reply"])])
    assert office.brain.prompts == []


async def test_an_empty_dictation_says_so_and_does_nothing(office):  # noqa: F811
    status, done = await run_shortcut(office, "", office.token)
    assert (status, done) == (400, [("speak", RECIPE["no_reply"])])
    assert office.brain.prompts == []


async def test_when_busy_it_speaks_the_busy_line_and_runs_no_action(office):  # noqa: F811
    office.brain.script["set an alarm for 7"] = ("Ok.", [{"kind": "alarm", "when": "7"}])
    await run_shortcut(office, "what time is it", office.token)
    status, done = await run_shortcut(office, "set an alarm for 7", office.token, soon=True)  # within ASK_GAP
    assert (status, done) == (409, [("speak", phone_module.ASK_BUSY)])
    assert office.brain.prompts == ["what time is it"]
    status, done = await run_shortcut(office, "set an alarm for 7", office.token)  # the same ask, later
    assert (status, done) == (200, [("speak", "Ok."), ("Create Alarm", {"when": "7"})])


async def test_resume_tools_from_the_phone_is_spoken_and_never_acted_on(office):  # noqa: F811
    status, done = await run_shortcut(office, "resume tools", office.token)
    assert (status, done) == (403, [("speak", phone_module.RESUME_AT_PC)])


async def test_a_turn_that_times_out_is_spoken_and_never_acted_on(office, monkeypatch):  # noqa: F811
    monkeypatch.setattr(phone_module, "ASK_TIMEOUT", 0.2)
    office.brain.script["slow"] = ("Ok.", [{"kind": "alarm", "when": "7"}])
    office.brain.hung = True
    status, done = await run_shortcut(office, "slow", office.token)
    assert (status, done) == (504, [("speak", phone_module.ASK_TIMED_OUT)])
    office.brain.hang.set()
    office.brain.hung = False
    await wait_for(lambda: office.hub.state == "idle")

"""#16: the "ARVEX status" and "Run ARVEX PC action" Shortcuts, checked against the phone server's real routes and
the voice commands, and what an automation's phrase does while ARVEX is asleep. No phone, no network: the routes run
in a test server. "How do I set up my shortcuts?" is in test_skill_siri_setup.py."""

import json
import re
from pathlib import Path

from aiohttp.test_utils import TestClient, TestServer

from arvex import phone as phone_module
from arvex.hub import UIHub
from arvex.phone import PhoneDevices, create_phone_app

from .test_confirm import running, wait_for  # noqa: F401  (running is a fixture)
from .test_phone_ask import ask, office  # noqa: F401  (office is a fixture)

ROOT = Path(__file__).resolve().parent.parent
STATUS = json.loads((ROOT / "shortcuts" / "arvex-status.json").read_text(encoding="utf-8"))
ACTION = json.loads((ROOT / "shortcuts" / "arvex-pc-action.json").read_text(encoding="utf-8"))
README = (ROOT / "shortcuts" / "README.md").read_text(encoding="utf-8")
VOICE = (ROOT / "docs" / "VOICE_COMMANDS.md").read_text(encoding="utf-8").lower()


def test_no_recipe_holds_a_token_or_an_address():
    for recipe in (STATUS, ACTION):
        text = json.dumps(recipe)
        assert not re.search(r"https://[a-z0-9-]+\.[a-z0-9-]+\.ts\.net", text)
        assert recipe["request"]["headers"] == {"Authorization": "Bearer {token}"}
        assert [q["variable"] for q in recipe["import_questions"]] == ["address", "token"]
        assert recipe["no_reply"].startswith("ARVEX didn't answer")


async def status_check(tmp_path, token_of) -> tuple[int, dict]:
    """GET the status recipe's request with the token `token_of(paired_token)` gives; the status and the JSON body."""
    devices = PhoneDevices(tmp_path / "phones.json")
    token = devices.pair(devices.new_code(), "iPhone")
    async with TestClient(TestServer(create_phone_app(UIHub(), devices))) as client:
        request = STATUS["request"]
        headers = {name: value.format(token=token_of(token)) for name, value in request["headers"].items()}
        answer = await client.request(request["method"], request["path"], headers=headers)
        body = await answer.json() if answer.content_type == "application/json" else {}
    return answer.status, body


async def test_the_status_recipe_reads_keys_check_really_returns(tmp_path):
    status, body = await status_check(tmp_path, lambda token: token)
    assert status == 200
    assert set(STATUS["response_keys"]) <= set(body)
    assert STATUS["speak"]["state"].format(state=body["state"]) == "ARVEX is idle."


async def test_a_wrong_token_gets_no_state_so_the_status_recipe_says_no_reply(tmp_path):
    status, body = await status_check(tmp_path, lambda token: "wrong-token")
    assert status == 401 and "state" not in body  # the recipe's first If: no state, speak no_reply


def test_the_pc_action_recipe_asks_like_the_siri_one_and_only_speaks():
    siri = json.loads((ROOT / "shortcuts" / "arvex.json").read_text(encoding="utf-8"))
    assert ACTION["request"]["method"] == siri["request"]["method"] and ACTION["request"]["path"] == "/api/ask"
    assert ACTION["response_keys"] == ["reply"] and ACTION["ignores"] == ["actions"]
    assert not any("Repeat" in step["action"] for step in ACTION["steps"])  # never acts on the phone


def test_every_menu_phrase_is_a_real_voice_command():
    assert 3 <= len(ACTION["menu"]) <= 5
    for phrase in ACTION["menu"]:
        assert f'"{phrase.lower()}"' in VOICE, phrase


def test_the_readme_has_inputs_outputs_automations_and_the_warning():
    part = README[README.index("## Two more Shortcuts and two automations (#16)"):]
    for words in ("**Input:**", "**Sends:**", "**You hear:**", "Arrive home", "Alarm is stopped",
                  "Ask Before Running", "never send a screenshot", "subtitles"):
        assert words in part, words
    assert "shortcuts/README.md" in (ROOT / "docs" / "IPHONE.md").read_text(encoding="utf-8")


# --- an automation's phrase while ARVEX is asleep (what the README's Arrive home relies on) -------------------

async def asleep(office):  # noqa: F811
    office.assistant.ask("go to sleep")
    await wait_for(lambda: office.hub.state == "sleeping")
    assert office.brain.prompts == []


async def test_a_phrase_from_the_phone_wakes_arvex_and_gets_a_reply(office):  # noqa: F811
    await asleep(office)
    response, body = await ask(office, "what is the capital of France")
    assert (response.status, body["reply"]) == (200, "Certainly.")
    assert office.brain.prompts == ["what is the capital of France"]
    assert office.hub.state != "sleeping"


async def test_wake_up_from_the_phone_wakes_arvex_but_gets_no_reply(office, monkeypatch):  # noqa: F811
    monkeypatch.setattr(phone_module, "ASK_TIMEOUT", 0.3)
    await asleep(office)
    response, body = await ask(office, "wake up")
    assert (response.status, body["reply"]) == (504, phone_module.ASK_TIMED_OUT)  # the README's "busy" line
    assert office.hub.state != "sleeping" and office.brain.prompts == []

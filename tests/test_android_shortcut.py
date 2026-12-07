"""The Android voice shortcut (#2149): HTTP Shortcuts posts to /api/ask with the phone's token and its script speaks
the reply and opens a phone job. The script also runs here in node with fake `speak`/`openUrl`/`showToast`; these
checks need no phone."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FOLDER = ROOT / "shortcuts" / "android"
SCRIPT = (FOLDER / "arvex-response.js").read_text(encoding="utf-8")
README = (FOLDER / "README.md").read_text(encoding="utf-8")

# Runs the script once in a fresh context with HTTP Shortcuts' `response` (or none) and records what it did.
RUNNER = """
const vm = require("vm");
const [script, response] = [process.argv[1], JSON.parse(process.argv[2])];
const calls = [];
const context = {
  speak: (text) => calls.push(["speak", text]),
  openUrl: (url) => calls.push(["openUrl", url]),
  showToast: (text) => calls.push(["showToast", text]),
};
if (response !== null) context.response = response;
vm.runInNewContext(script, context);
process.stdout.write(JSON.stringify(calls));
"""


@pytest.fixture(scope="module")
def run():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")

    def run_script(body: dict | str | None) -> list[list[str]]:
        response = None if body is None else {"body": body if isinstance(body, str) else json.dumps(body)}
        done = subprocess.run([node, "-e", RUNNER, SCRIPT, json.dumps(response)], capture_output=True, text=True,
                              encoding="utf-8", timeout=30, check=True)
        return json.loads(done.stdout)

    return run_script


def test_no_token_or_address_is_in_any_file():
    for text in (SCRIPT, README):
        assert not re.search(r"https://[a-z0-9-]+\.[a-z0-9-]+\.ts\.net", text)  # only the "...ts.net" placeholder
        assert not re.search(r"Bearer [A-Za-z0-9_-]{16,}", text)
    assert "{arvex_token}" in README


def test_the_recipe_asks_like_the_siri_shortcut():
    assert "`https://...ts.net/api/ask`" in README and "`Authorization` = `Bearer {arvex_token}`" in README
    assert "Encode as JSON string" in README  # what was said can't break the JSON body


def test_the_address_is_typed_into_the_url_so_a_passed_variable_cannot_move_the_token():
    assert "{arvex_address}" not in README
    assert "straight into the URL" in README


def test_the_script_runs_on_failure_too():
    assert "**Run on success** and **Run on failure**" in README
    assert "failure output **None**" in README


def test_the_script_speaks_the_reply_and_only_opens_the_phone_apps():
    assert "speak(reply)" in SCRIPT
    schemes = set(re.findall(r'"([a-z]+):', SCRIPT))
    assert schemes <= {"sms", "tel", "geo", "https", "spotify", "whatsapp", "mailto", "googlechrome"}, schemes
    assert "fetch(" not in SCRIPT and "sendIntent" not in SCRIPT  # it opens apps; it never sends anything itself


def test_every_value_in_an_address_is_encoded():
    built = re.findall(r"\"(?:sms|tel|geo|https):[^;]*;", SCRIPT)
    assert len(built) >= 4
    for line in built:
        assert "action." not in re.sub(r"enc\(action\.\w+\)", "", line), line


def test_the_kinds_are_the_four_a_link_can_open():
    for kind in ("message", "call", "directions", "open_app"):
        assert f'case "{kind}"' in SCRIPT


def test_a_reply_is_spoken(run):
    assert run({"reply": "You have two meetings.", "actions": []}) == [["speak", "You have two meetings."]]


def test_a_held_text_opens_messages_with_the_words_and_names_who_it_is_for(run):
    # The PC sends a message as only `to` and `text` (arvex/phone_actions.py), never a number.
    calls = run({"reply": "Done.", "actions": [{"kind": "message", "to": "Mum", "text": "On my way & soon"}]})
    assert calls == [["speak", "Done."], ["openUrl", "sms:?body=On%20my%20way%20%26%20soon"],
                     ["showToast", "ARVEX: pick Mum in Messages, then press send."]]


def test_a_call_opens_phone_or_says_there_is_no_number(run):
    assert run({"reply": "Done.", "actions": [{"kind": "call", "to": "Mum", "number": "+44 7700 900123"}]})[1] == [
        "openUrl", "tel:%2B44%207700%20900123"]
    assert run({"reply": "Done.", "actions": [{"kind": "call", "to": "Mum"}]})[1] == [
        "showToast", "ARVEX: no number on the PC for Mum, so call from your contacts."]


def test_an_app_name_like_constructor_gets_no_built_in_link(run):
    calls = run({"reply": "Opening.", "actions": [{"kind": "open_app", "app": "constructor"}]})
    assert calls[1] == ["openUrl", "https://play.google.com/store/search?q=constructor&c=apps"]


def test_only_the_first_address_opens_and_the_rest_are_named(run):
    calls = run({"reply": "Here.", "actions": [{"kind": "directions", "to": "home"},
                                               {"kind": "open_app", "app": "Spotify"},
                                               {"kind": "timer", "duration": "480"}]})
    assert calls == [["speak", "Here."], ["openUrl", "geo:0,0?q=home"],
                     ["showToast", "ARVEX: do the open_app yourself too; only one app opens at a time."],
                     ["showToast", "ARVEX: do the timer on the phone; a shortcut can't set it."]]


def test_a_busy_or_slow_answer_speaks_its_own_reply(run):
    # /api/ask answers 409 and 504 with a `reply`; the same script runs on failure.
    assert run({"reply": "I'm busy with another question.", "actions": []}) == [
        ["speak", "I'm busy with another question."]]


@pytest.mark.parametrize("body", [None, "", "<html>Bad gateway</html>", "null", {"ok": False, "error": ""},
                                  "constructor"])
def test_no_answer_or_a_strange_one_gives_the_tailscale_hint(run, body):
    assert run(body) == [["speak", "ARVEX didn't answer. Check that Tailscale is on and this phone is paired."]]


def test_a_json_refusal_speaks_its_own_error(run):
    # e.g. /api/ask's 504 "That took too long", which has no `reply`.
    assert run({"ok": False, "error": "That took too long. Try a shorter message."}) == [
        ["speak", "That took too long. Try a shorter message."]]


@pytest.mark.parametrize(("body", "said"), [
    ("Pair this phone first", "This phone isn't paired. Run the ARVEX pairing shortcut again."),
    ("Send JSON", "ARVEX couldn't read the question. Check the shortcut's Encode as JSON string option."),
])
def test_a_plain_text_refusal_points_at_the_phone_not_tailscale(run, body, said):
    # The 401 and 400 bodies are plain text, not JSON.
    assert run(body) == [["speak", said]]

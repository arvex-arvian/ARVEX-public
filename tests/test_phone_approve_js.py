"""The phone's confirm card and Face ID script (#14), driven in node with a fake DOM (tests/approve_harness.js)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.phone import PHONE_WEB_DIR


@pytest.fixture(scope="module")
def run():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("approve_harness.js")
    done = subprocess.run([node, str(harness), str(PHONE_WEB_DIR / "approve.js")],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def test_without_face_id_the_card_shows_the_action_countdown_and_approve_at_the_pc(run):
    assert run["plain"] == {"approveHidden": True, "note": "Approve that at the PC",
                            "action": "Text <b>Mum</b>. Shall I go ahead?", "left": "10 s", "shown": True}


def test_a_strong_question_never_shows_approve(run):
    assert run["strong"]["approveHidden"] and "yes, do it" in run["strong"]["note"]


def test_face_id_is_asked_with_the_pcs_challenge_and_the_answer_goes_back_encoded(run):
    assert run["face"] == {"approveHidden": False}
    assert run["cancelled"] == {"note": "Face ID was cancelled. Try again, deny, or answer at the PC.",
                                "disabled": False, "sent": 0}
    assert run["gets"][0] == {"challenge": [1, 2, 3], "rpId": "pc.ts.net", "uv": "required", "allow": [4]}
    approve, deny = run["sent"]
    assert approve == {"type": "confirm_approve", "id": "q2", "assertion": {
        "cred_id": "CQ", "client_data": "AQI", "auth_data": "Aw", "signature": "__4"}}
    assert deny == {"type": "confirm_deny", "id": "q2"}


def test_the_card_closes_on_its_own_id_or_after_the_countdown(run):
    assert run["stillOpen"] and run["closed"] and run["expired"]


def test_setup_fetches_options_first_then_registers_from_the_tap(run):
    assert run["setupShown"] and run["setupHidden"]
    assert run["gets"][-1] == {"create": [5, 6], "user": [8]}
    options, register = run["posts"]
    assert options == {"url": "/api/passkey/options", "auth": "Bearer tok", "body": None}
    assert register["url"] == "/api/passkey/register" and register["body"] == {
        "cred_id": "Bw", "client_data": "AQ", "auth_data": "Ag", "spki": "Aw", "alg": -7}
    assert run["errors"] == [["Face ID is set up for approvals.", True]]


def test_the_script_sets_pc_text_with_textcontent_only():
    assert "innerHTML" not in (PHONE_WEB_DIR / "approve.js").read_text(encoding="utf-8")

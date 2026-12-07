"""Phone actions from the page on Android (#2148): what the page can open, that only a tap opens it, which typed asks
take /api/ask, and what a failed ask shows. `link()` and `ask()` run in node (tests/phone_actions_harness.js)."""

import functools
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.phone import ASK_TIMEOUT, HOLD_SECONDS, PHONE_WEB_DIR

JS = (PHONE_WEB_DIR / "phone-actions.js").read_text(encoding="utf-8")
NOT_FROM_PAGE = "Android doesn't let a page do this one: do it on the phone."


@functools.cache
def run():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("phone_actions_harness.js")
    done = subprocess.run([node, str(harness), str(PHONE_WEB_DIR / "phone-actions.js")],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


# ---- link(): the addresses ---------------------------------------------------------------------------------------

def test_each_action_becomes_an_encoded_address_or_a_note():
    links = run()["links"]
    assert links[0] == {"label": "Open Messages (pick Mum)", "href": "sms:?body=I'm%20on%20my%20way%20%26%20late%3F"}
    assert links[1]["href"] == "sms:?body=hi"  # never a number as the address of a text
    assert links[2] == {"label": "Call Mum", "href": "tel:%2B44%207700%20900123"}
    assert links[3] == {"label": "Call Dad", "note": "No number on the PC for them: call from your contacts."}
    assert links[4] == {"label": "Directions to King's Cross", "href": "geo:0,0?q=King's%20Cross"}
    assert links[5] == {"label": "Open Spotify", "href": "spotify:"}
    assert links[9] == {"label": "timer", "note": NOT_FROM_PAGE}
    assert links[10] is None


def test_an_app_a_page_cant_open_says_so_instead_of_a_store_search():
    assert run()["links"][6] == {"label": "Open camera", "note": NOT_FROM_PAGE}


def test_an_unknown_or_odd_app_name_only_ever_searches_the_play_store():
    links = run()["links"]
    assert links[7]["href"] == "https://play.google.com/store/search?q=constructor&c=apps"  # not an inherited key
    assert links[8]["href"] == "https://play.google.com/store/search?q=javascript%3Aalert(1)&c=apps"


def test_only_these_address_schemes_are_ever_made():
    made = set(re.findall(r'`([a-z]+):', JS)) | set(re.findall(r'"([a-z]+):(?://|0,0|")', JS))
    assert made <= {"sms", "tel", "geo", "https", "spotify", "whatsapp", "mailto", "googlechrome"}, made


def test_nothing_is_opened_without_a_tap():
    assert "location" not in JS and "window.open" not in JS and ".click()" not in JS  # only the person's own tap


# ---- which typed asks take /api/ask --------------------------------------------------------------------------------

def test_an_ordinary_question_stays_on_the_socket_so_it_is_spoken_and_answered_in_full():
    routes = run()["routes"]
    assert routes["question"] is False and routes["yesBefore"] is False
    assert routes["text"] is True and routes["call"] is True and routes["open"] is True


def test_a_read_back_sends_the_next_line_the_same_way_until_the_hold_ends():
    out = run()
    assert out["readBack"]["answered"] is True and out["readBack"]["buttons"] == []
    assert out["readBack"]["sent"] == {"url": "/api/ask", "method": "POST", "auth": "Bearer tok",
                                       "body": {"text": "text Mum I'm on my way"}}
    assert out["readBack"]["yesNext"] is True and out["readBack"]["questionNext"] is True  # the PC cancels on a no
    assert out["holdOver"] is False  # HOLD_SECONDS later the PC has dropped it, so the socket again
    assert f"HOLD_MS = {int(HOLD_SECONDS * 1000)};" in JS


def test_the_yes_shows_the_button_and_the_next_question_goes_back_to_the_socket():
    out = run()
    button = {"tag": "a", "text": "Open Messages (pick Mum)", "href": "sms:?body=I'm%20on%20my%20way"}
    assert out["yes"] == {"answered": True, "afterYes": False, "buttons": [button]}
    assert out["opened"]["buttons"] == [{"tag": "a", "text": "Open Spotify", "href": "spotify:"}]
    assert out["opened"]["next"] is False


# ---- a failed ask --------------------------------------------------------------------------------------------------

def test_a_revoked_token_goes_back_to_pairing_with_no_blank_reply():
    out = run()["unpaired"]
    assert out == {"answered": False, "lines": [], "errors": [],
                   "unpaired": ["This phone isn't paired any more. Ask ARVEX for a new code."]}


@pytest.mark.parametrize("case", ["stopped", "badRequest"])
def test_an_answer_that_isnt_arvexs_shows_an_error_not_an_empty_line(case):
    out = run()[case]
    assert out == {"answered": False, "lines": [], "errors": ["ARVEX didn't answer. Is it running on the PC?"]}


def test_busy_and_timed_out_show_the_pcs_own_line_and_keep_the_text():
    out = run()
    assert out["busy"] == {"answered": False, "lines": [["text Mum hi", "I'm still on the last one."]], "errors": [],
                           "next": False}
    assert out["timedOut"] == {"answered": False, "lines": [["call Dad", "That took too long."]], "errors": []}


def test_no_network_shows_not_connected():
    assert run()["offline"] == {"answered": False, "errors": ["Not connected to ARVEX yet."], "timers": 0}


def test_a_hung_request_is_given_up_a_little_after_the_pc_would_and_says_so():
    out = run()
    assert out["hangBefore"] == {"timers": 1, "errors": []}
    assert ASK_TIMEOUT * 1000 < out["hangAt"] <= ASK_TIMEOUT * 1000 + 10000
    assert out["hang"] == {"answered": False, "errors": ["ARVEX took too long to answer. Try again."], "buttons": [],
                           "timers": 0}


# ---- the page around it --------------------------------------------------------------------------------------------

def test_only_android_takes_the_ask_path_and_only_for_what_wants_it():
    panels = (PHONE_WEB_DIR / "phone-panels.js").read_text(encoding="utf-8")
    assert "ArvexPhoneActions.isAndroid(navigator.userAgent)" in panels
    assert "phoneActions && phoneActions.wants(text)" in panels
    assert "if (!answered && !input.value) input.value = text;" in panels  # a failed ask keeps what was typed


def test_the_page_loads_it_before_the_panels_and_the_offline_copy_keeps_it():
    page = (PHONE_WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert page.index("/static/phone-actions.js") < page.index("/static/phone-panels.js")
    assert '"/static/phone-actions.js"' in (PHONE_WEB_DIR / "sw.js").read_text(encoding="utf-8")

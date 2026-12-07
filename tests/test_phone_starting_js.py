"""The phone's "ARVEX is starting…" line (#930, web/phone/starting.js), driven in node (tests/starting_harness.js)."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.phone import PHONE_WEB_DIR
from arvex.starter import START_GAP

STARTING = "ARVEX is starting…"
STUCK = "ARVEX didn't finish starting"


def run(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("starting_harness.js")
    done = subprocess.run([node, str(harness), str(PHONE_WEB_DIR / "starting.js"), scenario],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def test_while_starting_the_line_shows_and_the_button_stays_hidden_until_online():
    out = run("starting_then_online")
    assert out["first"]["line"] == STARTING and out["first"]["button"] is False
    assert out["after10s"]["line"] == STARTING and out["after10s"]["button"] is False
    assert out["asksAfter"] - out["asksBefore"] == 1  # one poll every 3 s, however often the socket fails
    assert out["online"] == {**out["online"], "button": False, "line": "", "timers": 0}
    assert out["asksOnline"] == 0
    assert out["sent"] == {"url": "/starter/api/status", "auth": "Bearer tok", "method": "GET"}


def test_closed_shows_the_button_after_four_seconds_as_before():
    out = run("closed")
    assert out["at3s"]["button"] is False and out["at3s"]["line"] == ""
    assert out["at5s"]["button"] is True and out["at5s"]["line"] == ""


def test_running_but_not_linked_yet_keeps_todays_button():
    out = run("running")
    assert out["at5s"]["button"] is True and out["at5s"]["line"] == ""


def test_after_two_minutes_starting_it_says_so_and_brings_the_button_back():
    out = run("stuck")
    assert out["at109s"]["line"] == STARTING and out["at109s"]["button"] is False
    assert out["at115s"]["line"] == STUCK and out["at115s"]["stuck"] is True and out["at115s"]["button"] is True
    assert out["afterStart"]["line"] == STARTING and out["afterStart"]["button"] is False  # pressing Start: 2 min again


def test_a_closed_answer_restarts_the_two_minute_clock():
    out = run("starting_then_closed")
    assert out["closed"]["line"] == "" and out["closed"]["button"] is True  # closed before 2 min (say at the PC)
    assert out["startingAgain"]["line"] == STARTING and out["startingAgain"]["button"] is False


def test_a_start_that_dies_while_loading_says_so_and_keeps_saying_it():
    out = run("died_while_loading")
    # The starter's 2 min ran out and it says "closed": the line stays, so Dilshan knows to look at the PC.
    assert out["closed"] == {**out["closed"], "line": STUCK, "stuck": True, "button": True}
    assert out["startingAgain"] == {**out["startingAgain"], "line": STARTING, "stuck": False, "button": False}


def test_coming_up_after_the_phone_gave_up_takes_the_line_away():
    out = run("slow_start")
    assert out["gaveUp"]["line"] == STUCK
    assert out["running"] == {**out["running"], "line": "", "stuck": False, "button": True}  # as for "running" before


def test_the_link_coming_back_after_the_phone_gave_up_clears_everything():
    out = run("gave_up_then_online")
    assert out["online"] == {**out["online"], "line": "", "stuck": False, "button": False, "timers": 0}


def test_the_phone_gives_up_while_the_starter_still_says_starting():
    # After it opens run.bat the starter says "starting" for START_GAP, then "closed" if ARVEX died. The phone has to
    # give up before that, with room for a late first answer and one more ask, or "didn't finish" never shows.
    source = (PHONE_WEB_DIR / "starting.js").read_text(encoding="utf-8")
    stuck_ms, poll_ms = (int(re.search(rf"const {name} = (\d+);", source)[1]) for name in ("STUCK_MS", "POLL_MS"))
    assert stuck_ms + 2 * poll_ms <= START_GAP * 1000


def test_an_unreachable_starter_behaves_as_before_and_keeps_asking():
    out = run("unreachable")
    assert out["at1s"]["button"] is False and out["at5s"]["button"] is True
    assert out["at5s"]["line"] == "" and out["stillAsking"] is True


def test_an_odd_answer_is_ignored():
    out = run("odd_answers")
    assert [view["line"] for view in out["views"]] == ["", "", ""]
    assert out["views"][-1]["button"] is True and out["views"][-1]["asks"] == 3


def test_a_refused_token_stops_the_asking_until_it_can_work_again():
    out = run("unpaired")
    # One 401, then quiet for the rest of the offline spell: each ask would only add a refusal to starter.log.
    assert out["offline30s"] == {**out["offline30s"], "asks": 1, "button": True, "line": "", "timers": 0}
    assert out["offline60s"]["asks"] == 1
    assert out["nextSpell"] == {**out["nextSpell"], "asks": 2, "button": True, "timers": 0}  # linked again: one ask
    assert out["afterStart"] == {**out["afterStart"], "asks": 3, "line": STARTING, "button": False}


def test_too_many_asks_keep_the_last_answer():
    out = run("too_many_asks")
    assert out["nothingHeard"]["button"] is True and out["nothingHeard"]["line"] == ""  # as before
    assert out["starting"] == {**out["starting"], "line": STARTING, "button": False, "asks": 6}  # no flicker
    assert out["closed"] == {**out["closed"], "line": "", "button": True, "asks": 9}


def test_without_a_token_nothing_is_asked_and_no_button_shows():
    out = run("no_token")
    assert out["view"] == {**out["view"], "asks": 0, "button": False, "line": ""}


def test_the_page_loads_the_script_and_keeps_it_for_offline():
    html = (PHONE_WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert html.index('"/static/starting.js"') < html.index('"/static/phone.js"')
    assert 'id="starting" class="starting" role="status" hidden' in html
    assert '"/static/starting.js"' in (PHONE_WEB_DIR / "sw.js").read_text(encoding="utf-8")

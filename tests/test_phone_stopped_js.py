"""The phone's "ARVEX is stopped" page (#1579, web/phone/stopped.js), driven in node (tests/stopped_harness.js)."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.phone import PHONE_WEB_DIR

CLOSED = "ARVEX is closed on the PC."
STARTING = "Starting…"
RUNNING = "ARVEX is running. Opening…"


def run(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("stopped_harness.js")
    done = subprocess.run([node, str(harness), str(PHONE_WEB_DIR / "stopped.js"), scenario],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def test_without_a_token_it_says_pair_first_and_has_no_button():
    out = run("no_token")
    assert out["view"] == {**out["view"], "pair": True, "button": False, "state": "", "asks": 0}
    assert out["afterTap"]["asks"] == 0  # nothing reaches the starter without a token


def test_start_shows_starting_then_opens_the_normal_page_once_arvex_answers():
    out = run("start_then_running")
    assert out["closed"] == {**out["closed"], "button": True, "state": CLOSED, "pair": False}
    assert out["sent"] == {"url": "/starter/api/start", "method": "POST", "auth": "Bearer tok"}
    assert out["starting"] == {**out["starting"], "button": False, "state": STARTING}
    assert out["running"]["reloads"] == 1 and out["running"]["state"] == RUNNING
    assert out["later"]["reloads"] == 1  # at most one reload every 5 s


def test_running_while_slash_is_still_the_stopped_page_never_reloads():
    out = run("running_but_slash_still_stopped")  # e.g. the face is up but the phone server isn't yet
    assert out["view"]["reloads"] == 0 and out["view"]["button"] is False


def test_a_refused_token_stops_asking_and_says_pair_first():
    out = run("unpaired")
    assert out["view"] == {**out["view"], "pair": True, "button": False}
    assert out["asksAfter"] == 0


def test_a_refused_start_says_pair_first():
    out = run("start_refused")
    assert out["view"] == {**out["view"], "pair": True, "button": False}


def test_a_failed_start_says_why_and_brings_the_button_back():
    out = run("start_failed")
    assert out["view"] == {**out["view"], "button": True, "note": "The PC couldn't start ARVEX."}


def test_no_answer_from_the_starter_says_so():
    out = run("no_starter")
    assert out["view"] == {**out["view"], "note": "Can't reach the starter on the PC.", "button": True}

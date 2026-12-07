"""The voice enrolment card (#255): every phase of web/enrol.js with fake backend messages, run in node.

No browser, microphone or speakers: `reduce` and `describe` are plain functions fed the same messages the
backend sends (see tests/test_voice_enrol.py for the backend side).
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from .web_files import web_text

WEB_DIR = Path(__file__).resolve().parent.parent / "web"
node = shutil.which("node")
needs_node = pytest.mark.skipif(node is None, reason="node isn't installed")

STEP = {"type": "enrol", "phase": "step", "n": 3, "total": 6, "sentence": "The quick brown fox."}


def run(expression: str):
    """Evaluate `expression` (JavaScript, with `E` = the enrol module and `step`) and return its JSON."""
    script = ("const E = require(process.argv[1]); const step = JSON.parse(process.argv[2]);"
              f"console.log(JSON.stringify({expression}));")
    # Node writes UTF-8 ("…" in the labels); Windows would decode it with its code page without `encoding`.
    done = subprocess.run([node, "-e", script, str(WEB_DIR / "enrol.js"), json.dumps(STEP)],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def view(*messages, state="idle"):
    sequence = json.dumps(list(messages))
    return run(f"E.describe({sequence}.reduce((model, m) => E.reduce(model, m), null), {json.dumps(state)})")


def labels(v):
    return [b["label"] for b in v["buttons"]]


@needs_node
def test_a_step_shows_the_count_the_sentence_and_the_record_button():
    v = view(STEP)
    assert v["progress"] == "Step 3 of 6" and v["sentence"] == "The quick brown fox."
    assert labels(v) == ["Record", "Cancel"] and v["buttons"][0]["primary"]
    assert v["total"] == 6 and v["dots"] == 2  # two lines done, the third is current
    assert v["showMeter"] and not v["rec"] and "ready" in v["hint"] and "WAV" in v["hint"]


@needs_node
def test_recording_shows_the_red_sign_and_a_live_meter_then_checking():
    recording = {"type": "enrol", "phase": "recording"}
    live = view(STEP, recording, state="listening")
    assert live["rec"] and live["meter"] and labels(live) == ["Recording…", "Cancel"]
    assert live["buttons"][0]["disabled"]
    checking = view(STEP, recording, state="thinking")
    assert not checking["rec"] and checking["result"] == "Checking" and labels(checking)[0] == "Checking…"


@pytest.mark.parametrize("word,text,kind", [
    ("great", "Great", "good"),
    ("too_quiet", "Too quiet: a little louder", "retry"),
    ("too_noisy", "Too much background noise", "retry"),
    ("too_short", "Too short: read the whole line", "retry"),
])
@needs_node
def test_each_result_word_has_its_own_line(word, text, kind):
    v = view(STEP, {"type": "enrol", "phase": "recording"},
             {"type": "enrol", "phase": "result", "n": 3, "result": word})
    assert v["result"] == text and v["kind"] == kind
    assert v["dots"] == (3 if word == "great" else 2)  # only a great clip fills its dot
    assert labels(v) == (["Record", "Cancel"] if word == "great" else ["Redo", "Cancel"])


@needs_node
def test_after_three_misses_the_card_adds_advice():
    v = view(STEP, {"type": "enrol", "phase": "result", "n": 3, "result": "too_noisy", "advice": True})
    assert "quieter room" in v["hint"]


@needs_node
def test_a_dropped_file_that_fails_the_checks_keeps_the_card_on_its_step():
    v = view(STEP, {"type": "enrol", "phase": "result", "n": 0, "result": "too_short", "upload": True})
    assert v["result"].startswith("Too short") and v["dots"] == 2 and v["progress"] == "Step 3 of 6"


@needs_node
def test_saving_has_no_buttons_and_fills_the_dots():
    v = view(STEP, {"type": "enrol", "phase": "saving"})
    assert v["result"] == "Saving your voiceprint" and v["buttons"] == [] and v["dots"] == 6


@needs_node
def test_the_test_step_asks_for_hello_arvex_and_a_short_one_is_redone():
    test = {"type": "enrol", "phase": "test"}
    v = view(STEP, test)
    assert v["sentence"] == "Say: Hello ARVEX" and v["progress"] == "Test" and labels(v) == ["Record", "Cancel"]
    again = view(STEP, test, {"type": "enrol", "phase": "test", "retry": True})
    assert "again" in again["result"] and labels(again)[0] == "Redo"


@pytest.mark.parametrize("verdict,word,bars", [("strong", "Strong", 3), ("ok", "OK", 2), ("weak", "Weak", 1)])
@needs_node
def test_the_verdict_is_a_word_with_bars_and_no_numbers(verdict, word, bars):
    v = view(STEP, {"type": "enrol", "phase": "verdict", "verdict": verdict})
    assert v["result"] == word and v["bars"] == bars and v["kind"] == f"verdict-{verdict}"
    assert not any(ch.isdigit() for ch in v["result"] + v["hint"])
    assert labels(v) == (["Record 3 more", "Close"] if verdict == "weak" else ["Close"])


@needs_node
def test_a_final_weak_verdict_offers_no_more_and_gives_advice():
    v = view(STEP, {"type": "enrol", "phase": "verdict", "verdict": "weak", "final": True})
    assert labels(v) == ["Close"] and "quieter room" in v["hint"]


@needs_node
def test_unknown_words_from_the_backend_are_ignored_or_made_safe():
    assert view(STEP, {"type": "enrol", "phase": "result", "n": 3, "result": "<img src=x>"})["result"] == ""
    assert view(STEP, {"type": "enrol", "phase": "verdict", "verdict": "<b>"})["result"] == "Weak"
    assert view(STEP, {"type": "enrol", "phase": "bogus"})["progress"] == "Step 3 of 6"


@pytest.mark.parametrize("phase", ["unavailable", "error"])
@needs_node
def test_unavailable_and_error_show_only_the_message_and_close(phase):
    v = view({"type": "enrol", "phase": phase, "message": "Voice ID needs extra packages."})
    assert v["sentence"] == "Voice ID needs extra packages." and labels(v) == ["Close"]
    assert v["total"] == 0 and not v["meter"] and not v["showMeter"]


@needs_node
def test_done_has_no_buttons_and_closed_clears_the_card():
    assert view(STEP, {"type": "enrol", "phase": "done"})["buttons"] == []
    assert view(STEP, {"type": "enrol", "phase": "closed"}) is None


@needs_node
def test_the_meter_rises_fast_falls_slowly_and_lights_segments():
    assert run("E.smooth(0, 1, 25, 50, 250)") == pytest.approx(0.5)
    assert run("E.smooth(1, 0, 25, 50, 250)") == pytest.approx(0.9)
    assert run("[E.litSegments(0, 24), E.litSegments(0.5, 24), E.litSegments(1, 24), E.litSegments(7, 24), "
               "E.litSegments('x', 24)]") == [0, 12, 24, 24, 0]


@needs_node
def test_files_are_checked_before_they_are_sent():
    assert run("E.refuseFile({name: 'me.wav', size: 1000})") == ""
    assert "WAV" in run("E.refuseFile({name: 'me.mp3', size: 1000})")
    assert "50 MB" in run("E.refuseFile({name: 'me.wav', size: 51 * 1024 * 1024})")
    assert run("E.refuseFile(null)") != ""


def test_the_page_wires_the_card_to_the_backend_messages():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    for needle in ('id="enrol"', 'role="dialog"', 'id="enrol-meter"', "/static/enrol.css", "<kbd>L</kbd>"):
        assert needle in html
    assert html.index("/static/enrol.js") < html.rindex("<script src")  # ready before app.js
    app = web_text("app.js")
    assert 'case "enrol":' in app and "enrol.apply(msg.enrol, true)" in app  # the live message and the reload hello
    assert "enrol.onLevel(msg.value)" in app and "enrol.key(e)" in app
    script = web_text("enrol.js")
    assert "/api/voice/enrol" in script and '"X-ARVEX": "1"' in script
    assert "innerHTML" not in script and "getUserMedia" not in script  # text only; the backend owns the microphone
    css = (WEB_DIR / "enrol.css").read_text(encoding="utf-8")
    assert "prefers-reduced-motion" in css and "--enrol-face-dim" in css and "--enrol-sentence-size" in css


def test_enrol_script_parses():
    if node is None:
        pytest.skip("node isn't installed")
    done = subprocess.run([node, "--check", str(WEB_DIR / "enrol.js")], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr

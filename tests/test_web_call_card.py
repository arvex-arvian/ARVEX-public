"""The call card on the face (#1358), driven in node by tests/call_card_harness.js with a fake DOM and manual clock."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.server import WEB_DIR

from .web_files import web_text

CHIPS = ["DIALING", "ON THE CALL", "ENDED", "REDIAL", "BOOKED"]


def run_call(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("call_card_harness.js")
    done = subprocess.run([node, str(harness), str(WEB_DIR / "call-card.js"), scenario],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def chips(view):
    return [cls for _, cls in view["chips"]]


def test_dialing_shows_who_goal_the_lit_first_chip_and_a_hang_up_button():
    out = run_call("dialing_lights_the_first_chip_and_shows_hang_up")
    assert out["open"] and out["on"] and out["calling"] and out["label"] == "Call"
    assert out["title"] == "Luigi's" and out["goal"] == "Table for 3, 7pm tonight"
    assert [label for label, _ in out["chips"]] == CHIPS
    assert chips(out) == ["on live", "", "", "", ""]
    assert out["hangup"] and out["buttonTag"] == "button" and not out["note"]
    assert out["summary"] is None and out["tag"] is None  # no summary or outcome before the call ends


def test_each_stage_lights_its_chip_dims_the_earlier_ones_and_shows_the_outcome_only_at_the_end():
    out = run_call("each_stage_lights_its_chip_and_dims_earlier_ones")
    assert chips(out["on_call"]) == ["done", "on live", "", "", ""] and out["on_call"]["hangup"]
    assert out["on_call"]["tag"] is None and out["on_call"]["summary"] is None
    assert chips(out["ended"]) == ["done", "done", "on", "", ""] and not out["ended"]["hangup"]
    assert out["ended"]["summary"] == "7 is full, 8 is free"
    assert out["ended"]["tag"] == ["call-tag call_back_needed", "Call back needed"]
    assert chips(out["redial"]) == ["done", "done", "done", "on live", ""] and out["redial"]["hangup"]
    assert chips(out["booked"]) == ["done", "done", "done", "done", "on"] and not out["booked"]["hangup"]
    assert out["booked"]["tag"] == ["call-tag booked", "Booked"]  # booked always means the outcome is booked


def test_a_bad_stage_or_a_missing_who_drops_the_whole_message():
    out = run_call("bad_messages_are_dropped")
    assert out["results"] == [False] * 8
    assert out["open"] is False and out["on"] is False and out["calling"] is False and out["kids"] == 0


def test_a_bad_outcome_drops_only_that_field():
    out = run_call("a_bad_outcome_drops_only_that_field")
    for view in (out["bad"], out["proto"]):
        assert view["open"] and view["summary"] == "No answer" and view["tag"] is None


def test_long_text_is_cut_and_only_the_last_six_good_lines_are_kept():
    out = run_call("long_text_is_cut_and_only_the_last_six_lines_are_kept")
    assert (out["who"], out["goal"], out["summary"]) == (60, 120, 160)
    assert out["lines"] == [[f"L{i}", 16, 160] for i in range(3, 9)]  # malformed lines skipped, oldest dropped


def test_portrait_shows_the_last_three_lines():
    assert run_call("portrait_shows_three_lines") == [["ARVEX", f"line {i}"] for i in (3, 4, 5)]


def test_call_text_is_shown_as_text():
    out = run_call("markup_is_shown_as_text")
    assert out["title"] == "<img src=x onerror=1>" and out["goal"] == "<b>x</b>" and out["summary"] == "<i>s</i>"
    assert out["lines"] == [["<u>L</u>", "<script>1</script>"]]


def test_the_card_stays_up_for_the_whole_call():
    out = run_call("stays_up_during_the_call")
    assert out["open"] and out["on"] and chips(out)[1] == "on live"


def test_the_card_hides_twelve_seconds_after_the_call_ends_and_leaves_no_text():
    out = run_call("hides_twelve_seconds_after_ended_and_empties_the_dom")
    assert out["before"] is True
    assert out["fading"] == {"open": False, "on": False, "calling": False}
    assert out["text"] == [] and out["kids"] == 0
    assert run_call("booked_also_hides_after_twelve_seconds") == {"open": False}
    assert run_call("a_redial_after_ended_cancels_the_hide") == {"open": True}


def test_hide_and_hide_now_empty_the_card_even_mid_fade():
    out = run_call("hide_message_and_hide_now")
    assert out["faded"] == {"open": False, "kids": 0, "calling": False}
    assert out["now"] == {"open": False, "kids": 0}
    assert out["fadeThenNow"] == {"kids": 0}
    assert out["twice"] == {"kids": 0} and out["timers"] == 0


def test_a_new_card_during_the_fade_stays_up():
    out = run_call("a_new_card_during_the_fade_stays")
    assert out["open"] and out["on"] and out["summary"] == "back"


def test_hang_up_sends_the_call_id_at_most_once_a_second_and_shows_the_note():
    out = run_call("hang_up_sends_once_a_second_with_the_call_id")
    assert out["first"] == {"sent": [{"type": "call_hangup", "id": "c1"}], "disabled": True, "note": True}
    assert out["again"] == {"disabled": False, "sent": 1}
    assert out["sent"] == 2


def test_the_hang_up_note_stays_for_that_call_only():
    out = run_call("hang_up_note_stays_for_the_same_call_and_goes_for_a_new_one")
    assert out["ended"]["note"] and not out["ended"]["hangup"]
    assert not out["next"]["note"] and out["next"]["hangup"]


def test_no_hang_up_once_the_call_is_over_and_a_bad_id_never_goes_back():
    assert run_call("no_hang_up_once_the_call_is_over") == {"hangup": False, "sent": []}
    assert run_call("a_bad_id_is_not_sent") == [{"type": "call_hangup", "id": ""}]


def test_enter_and_space_belong_to_the_focused_hang_up_button_only():
    assert run_call("owns_enter_and_space_only_on_its_focused_button") == {
        "before": False, "unfocused": False, "enter": True, "space": True, "other": False}


def test_the_face_page_wires_in_the_call_card():
    app = web_text("app.js")
    assert 'case "call":' in app and "callCard.hide();" in app
    assert "listCard.hide(true); callCard.hide(true);" in app  # the confirm card wins over both
    assert "!callCard.isOpen() && !confirmCard.isOpen()) listCard.show(msg)" in app  # the call card wins over a list
    assert "if (msg.call && !confirmCard.isOpen()) showCall(msg.call)" in app  # a reload mid-call
    assert "callCard.ownsKey(e)" in app
    assert '"hide the call card" : "show the call card"' in app  # O
    assert 'params.get("card") === "call"' in app
    escape = app[app.index('e.key === "Escape") {\n      listCard.hide()'):]
    assert "callCard" not in escape[:escape.index("} else if")]  # Esc stops speech, never the call card
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert "/static/call-card.css" in html and "<kbd>O</kbd>" in html
    assert html.index("/static/call-card.js") < html.index("/static/app.js")
    css = (WEB_DIR / "call-card.css").read_text(encoding="utf-8")
    assert "body.calling .list-card:not(.call-card)" in css and "body.confirming .call-card" in css
    assert "--call-lines-max: 6;" in css and "MAX_LINES = 6;" in (WEB_DIR / "call-card.js").read_text(encoding="utf-8")

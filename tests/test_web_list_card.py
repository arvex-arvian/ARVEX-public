"""The list card on the face (#625), driven in node by tests/list_card_harness.js with a fake DOM and a manual clock."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.server import WEB_DIR

from .web_files import web_text


def run_list(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("list_card_harness.js")
    done = subprocess.run([node, str(harness), str(WEB_DIR / "list-card.js"), scenario],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def test_a_list_shows_its_name_with_open_items_first_and_done_last():
    out = run_list("shows_name_open_first_and_done_last")
    assert out["on"] and out["title"] == "Shopping" and out["label"] == "List · 2 of 3 open"
    assert [(r["text"], r["done"]) for r in out["rows"]] == [("milk", False), ("eggs", False), ("batteries", True)]


def test_a_long_list_shows_seven_rows_and_a_more_line():
    out = run_list("caps_rows_with_a_more_line")
    assert out["rows"] == 7 and out["more"] == "+4 more" and out["moreClass"] == "list-more"
    assert run_list("exactly_eight_items_have_no_more_line") == {"rows": 8, "children": 10}


def test_portrait_shows_fewer_rows():
    assert run_list("caps_rows_in_portrait") == {"rows": 4, "more": "+7 more"}


def test_list_text_is_shown_as_text_and_cut_to_a_sane_length():
    out = run_list("markup_is_shown_as_text")
    assert out["row"] == "<b>milk</b>" and out["title"] == "<img src=x onerror=1>" and out["tags"] == ["span", "span"]
    assert run_list("long_text_is_cut")["len"] == 120


def test_malformed_list_messages_and_items_are_ignored():
    assert run_list("malformed_messages_are_ignored") == {"open": False, "on": False, "kids": 0}
    assert run_list("bad_items_are_dropped")["rows"] == [{"text": "ok", "done": False, "changed": False}]


def test_the_changed_item_glows_for_two_and_a_half_seconds_then_lets_go():
    out = run_list("changed_item_is_highlighted_then_released")
    assert [r["changed"] for r in out["during"]] == [False, True]
    assert [r["changed"] for r in out["stillHeld"]] == [False, True]
    assert not any(r["changed"] for r in out["after"])


def test_a_ticked_item_keeps_its_place_struck_through_then_moves_to_the_done_group():
    out = run_list("ticked_item_stays_in_place_struck_then_moves_to_done")
    assert [(r["text"], r["done"], r["changed"]) for r in out["during"]] == [
        ("eggs", False, False), ("tea", False, False), ("milk", True, True)]
    assert [(r["text"], r["done"]) for r in out["after"]] == [("eggs", False), ("tea", False), ("milk", True)]


def test_a_new_list_replaces_the_old_card_in_place():
    out = run_list("replacing_keeps_the_card_on_and_swaps_contents")
    assert out["on"] and out["title"] == "B" and [r["text"] for r in out["rows"]] == ["two"]


def test_the_card_hides_after_twelve_seconds_and_leaves_no_item_text_in_the_dom():
    out = run_list("auto_hides_after_twelve_seconds_and_empties_the_dom")
    assert out["before"] == {"open": True, "on": True}
    assert out["fading"]["open"] is False and out["fading"]["on"] is False
    assert out["text"] == [] and out["kids"] == 0


def test_hiding_clears_the_text_and_hiding_nothing_is_harmless():
    gone = {"open": False, "on": False, "kids": 0}
    assert run_list("hide_clears_text_and_a_hide_with_nothing_open_is_harmless") == gone
    assert run_list("hide_now_empties_at_once") == gone


def test_the_twelve_seconds_count_from_the_end_of_speech():
    assert run_list("speaking_holds_the_clock_until_speech_ends") == {
        "whileSpeaking": True, "justBefore": True, "after": False}


def test_the_next_listening_turn_hides_the_card():
    assert run_list("next_listening_turn_hides_it_once_but_a_repeat_does_not_matter") == {
        "hidden": False, "stillShown": True}  # a repeated listening message is the same turn: it hides nothing


def test_the_follow_up_listen_after_a_reply_keeps_the_card_and_its_twelve_seconds():
    assert run_list("follow_up_listen_keeps_the_card_and_runs_the_clock") == {
        "afterSpeech": True, "justBefore": True, "after": False}


def test_a_new_request_or_a_fresh_turn_after_the_follow_up_hides_the_card():
    assert run_list("a_request_heard_in_the_follow_up_hides_it") == {"transcribing": True, "after": False}
    assert run_list("a_fresh_turn_after_the_follow_up_hides_it") == {"idle": True, "after": False}


def test_thinking_again_inside_the_same_reply_keeps_the_card():
    assert run_list("a_tool_step_inside_the_reply_does_not_hide_it") == {"open": True}


def test_a_sample_card_never_auto_hides_and_a_new_card_cancels_a_pending_clear():
    assert run_list("sticky_card_never_auto_hides") == {"open": True, "on": True}
    assert run_list("a_new_card_cancels_the_old_clear") == {"open": True, "on": True, "title": "B"}


def test_the_face_page_wires_in_the_list_card():
    app = web_text("app.js")
    assert 'case "list":' in app and "listCard.hide(true)" in app
    assert "listCard.onState(msg.state, msg.detail)" in app  # the follow-up listen must not hide the card
    assert "!confirmCard.isOpen()) listCard.show(msg)" in app  # the confirm card always wins
    assert "listCard.hide();  // one press clears the screen" in app
    assert 'params.get("card") === "list"' in app
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert "/static/list-card.css" in html and html.index("/static/list-card.js") < html.index("/static/app.js")


# --- the bar card (#788: reply speed) -------------------------------------------------------------------------------
def test_a_bar_card_shows_a_row_per_day_today_last_with_a_tick_at_the_recent_average():
    out = run_list("bars_show_one_row_per_day_with_a_tick_and_a_note")
    assert out["label"] == "Reply speed · first word" and out["title"] == "Today 2.6 s" and out["aria"] == "Reply speed"
    assert [r["day"] for r in out["rows"]] == ["Tue", "Wed", "Thu", "Fri", "Sun", "Mon", "Today"]
    assert [r["today"] for r in out["rows"]] == [False] * 6 + [True]
    assert out["rows"][-1]["value"] == "2.6 s" and out["rows"][-1]["bar"] == "0.909"  # 2.6 / (1.1 x 2.6)
    assert {r["tick"] for r in out["rows"]} == {"62.9%"}  # 1.8 s on the same scale, across every bar
    assert out["note"] == [["bar-slow", "Slower than usual · "], ["", "Last 7 days 1.8 s · slowest: the voice"]]


def test_a_bar_card_in_portrait_keeps_the_last_five_days():
    assert [r["day"] for r in run_list("bars_in_portrait_show_the_last_five_days")["rows"]] == [
        "Thu", "Fri", "Sun", "Mon", "Today"]


def test_a_bar_card_drops_bad_values_clamps_big_ones_and_shows_text_as_text():
    out = run_list("bars_drop_bad_values_and_clamp_big_ones")
    assert [(r["day"], r["value"]) for r in out["rows"]] == [("<b>Wed</b>", "30.0 s"), ("Thu", "0.0 s")]
    assert out["rows"][1]["bar"] == "0.000"
    assert all(r["tick"] is None for r in out["rows"]) and out["note"] is None  # ref and note weren't usable


def test_a_bar_card_hides_like_any_card_and_a_list_after_it_is_a_list_again():
    assert run_list("bars_hide_like_any_card") == {"open": False, "kids": 0}
    out = run_list("a_list_after_bars_is_a_list_again")
    assert out["label"] == "List · 1 of 1 open" and out["aria"] == "List"
    assert out["rows"] == [{"text": "milk", "done": False, "changed": False}]


def test_the_face_page_wires_in_the_speed_chart_key_and_sample():
    app = web_text("app.js")
    assert 'send({ type: "ask", text: "show my speed chart" })' in app
    assert 'params.get("card") === "speed"' in app
    assert "<kbd>R</kbd> reply speed" in (WEB_DIR / "index.html").read_text(encoding="utf-8")
    css = (WEB_DIR / "list-card.css").read_text(encoding="utf-8")
    assert ".bar-fill { animation: none; }" in css  # reduced motion: no growing bars

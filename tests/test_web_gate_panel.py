"""The voice gate panel on the face (#898), driven in node by tests/gate_panel_harness.js with a fake DOM and a manual
clock. The voice commands and the event sent on open are tests/test_voicegate_panel.py."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.server import WEB_DIR

from .web_files import web_text


def run_panel(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("gate_panel_harness.js")
    done = subprocess.run([node, str(harness), str(WEB_DIR / "gate-panel.js"), scenario],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True,
                          env={**os.environ, "TZ": "UTC"})
    return json.loads(done.stdout)


def test_the_panel_is_hidden_on_load_and_an_ignored_voice_does_not_open_it():
    out = run_panel("hidden_on_load_and_events_while_shut_show_nothing")
    assert out == {"on": False, "open": False, "rows": 0, "emptyHidden": True, "role": "region",
                   "title": "Ignored voices", "modal": None}  # not modal: Space still talks while it is up


def test_rows_show_local_time_two_decimal_score_media_tag_and_the_threshold_that_applied():
    out = run_panel("rows_show_time_score_media_and_threshold_ticks")
    assert out["on"] and out["emptyHidden"] and not out["limitsHidden"]
    assert out["limits"] == "0.40 · media 0.55"
    assert out["rows"] == [
        {"time": "21:04:17", "score": "0.41", "media": True, "fill": "0.410", "tick": "55.0%", "isNew": False},
        {"time": "20:58:02", "score": "0.36", "media": False, "fill": "0.364", "tick": "40.0%", "isNew": False},
    ]


def test_at_most_five_rows_and_bad_items_are_dropped():
    rows = run_panel("at_most_five_rows_and_bad_items_dropped")["rows"]
    assert len(rows) == 5
    assert rows[0]["score"] == "0.20" and rows[0]["media"] is False  # media must be true, not truthy
    assert [r["score"] for r in rows[1:]] == ["0.00", "0.10", "0.20", "0.30"]


def test_an_empty_list_says_so_and_without_a_gate_the_threshold_line_is_hidden():
    out = run_panel("empty_list_says_so_and_no_gate_hides_the_limits")
    assert out["opened"] == {"emptyHidden": True, "rows": 0}  # no flash of "No voices" before the list arrives
    assert out["emptyHidden"] is False and out["emptyText"] == "No voices ignored yet."
    assert out["limitsHidden"] is True and out["limits"] == ""


def test_malformed_messages_leave_the_list_alone():
    assert run_panel("malformed_messages_are_ignored") == {"rows": 1, "limits": "0.40 · media 0.55"}


def test_a_new_voice_updates_in_place_tints_the_top_row_and_restarts_the_timer():
    out = run_panel("a_new_voice_updates_in_place_and_tints_the_top_row")
    assert [r["isNew"] for r in out["first"]] == [False]  # the list sent on open is not "new"
    assert [(r["score"], r["isNew"]) for r in out["during"]] == [("0.20", True), ("0.30", False)]
    assert out["held"] is True and out["after"] is False
    assert out["stillOpen"] and out["on"]
    assert run_panel("the_same_list_again_tints_nothing") == {"isNew": False}


def test_it_closes_by_itself_after_a_minute_tells_the_backend_and_removes_the_rows():
    out = run_panel("auto_closes_after_a_minute_and_removes_the_rows")
    assert out["before"] is True
    assert out["fading"] == {"open": False, "on": False, "closes": 1}
    assert out["rows"] == 0 and out["text"] == [] and out["limits"] == "" and out["closes"] == 1


def test_the_close_button_tells_the_backend_and_a_close_from_the_backend_does_not():
    out = run_panel("close_button_tells_the_backend_and_a_backend_close_does_not")
    assert out["byButton"] == {"open": False, "closes": 1}
    assert out == {**out, "open": False, "closes": 1, "rows": 0, "timers": 0}


def test_reopening_during_the_fade_keeps_the_new_list():
    assert run_panel("reopening_during_the_fade_keeps_the_new_rows") == {"open": True, "rows": ["0.25"]}


def test_the_time_is_hh_mm_ss():
    assert run_panel("clock_is_local_hh_mm_ss") == {"at": "21:04:17", "midnight": "00:00:05"}


def test_the_page_wires_in_the_panel_without_innerhtml():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert "/static/gate-panel.css" in html and html.index("/static/gate-panel.js") < html.index("/static/app.js")
    assert "<kbd>I</kbd> ignored voices" in html
    js = (WEB_DIR / "gate-panel.js").read_text(encoding="utf-8")
    assert "innerHTML" not in re.sub(r"/\*.*?\*/", "", js, flags=re.S)
    app = web_text("app.js")
    assert '"show ignored voices"' in app and '"hide ignored voices"' in app
    assert 'case "voices_ignored"' in app


def test_the_look_numbers_are_tokens_and_reduced_motion_drops_the_slide():
    css = (WEB_DIR / "gate-panel.css").read_text(encoding="utf-8")
    for token in ("--gate-top", "--gate-width", "--gate-new-hold: 2500ms", "--gate-in: 280ms", "--gate-out: 220ms"):
        assert token in css
    reduced = css.split("prefers-reduced-motion")[1]
    assert "animation: none" in reduced

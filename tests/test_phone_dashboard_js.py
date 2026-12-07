"""The phone Dashboard page script (#114), driven in node with a fake DOM (tests/dashboard_harness.js)."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.phone import PHONE_WEB_DIR


def run(scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("dashboard_harness.js")
    done = subprocess.run([node, str(harness), str(PHONE_WEB_DIR / "dashboard.js"), scenario],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def test_live_numbers_show_and_markup_in_a_label_is_only_text():
    out = run("live_and_empty")
    assert out["liveHidden"] is False and out["offlineHidden"] is True
    assert out["battery"] == "80% (plugged in)" and out["cpu"] == "12%"
    assert out["jobs"] == "<b>build</b> | running, 2 min"  # textContent: shown, never run
    assert out["watchers"] == "Not watching anything" and out["actions"] == "No actions yet"
    assert out["speed"] == "No replies timed yet"
    assert out["sent"][0] == {"url": "/api/dashboard", "auth": "Bearer tok"}


def test_slow_replies_show_their_reason_as_text():
    out = run("slow_replies")
    assert out["speed"] == "10:42:01 Slow 4.2 s | <i>The AI service took 3.1 s</i>"


def test_no_jobs_reads_plainly():
    out = run("no_jobs")
    assert out["jobs"] == "No jobs running" and out["battery"] == "No battery"


def test_an_unreachable_pc_says_offline_and_hides_the_old_numbers():
    out = run("offline_hides_numbers")
    assert out["liveHidden"] is True and out["offlineHidden"] is False
    assert out["title"] == "PC offline" and out["time"].startswith("Last updated ")


def test_offline_before_any_reading_says_so():
    out = run("offline_first")
    assert out["title"] == "PC offline" and out["time"] == "Not updated yet" and out["liveHidden"] is True


def test_a_forgotten_phone_is_told_to_pair_again():
    assert run("unpaired")["title"] == "Pair this phone again"


def test_stop_sends_stop_all_and_the_pcs_paused_message_shows_the_resume_line_once():
    out = run("stop_then_paused")
    assert out["sent"].count("stop_all") == 1  # the tap while paused sends nothing
    assert out["before"] == "Stopping..."
    assert out["paused"] == "Tools stopped. Resume at the PC." and out["pausedHidden"] is False
    assert out["stopDisabled"] is True and out["note"] == ""


def test_stop_without_a_connection_says_so():
    out = run("stop_offline")
    assert out["note"] == "Not connected to the PC. Try again." and out["paused"] == ""


def test_polling_stops_when_the_page_is_hidden_and_when_closed():
    out = run("hidden_page_stops_polling")
    assert out["pendingOpen"] == 1 and out["pendingHidden"] == 0 and out["callsHidden"] == 1
    assert out["calls"] == 2  # coming back reads again at once
    assert run("closed_stops_polling")["pending"] == 0


def test_the_page_has_no_resume_button_and_the_stop_button_is_big_and_red():
    html = (PHONE_WEB_DIR / "index.html").read_text(encoding="utf-8")
    dash = html[html.index('id="dash"'):html.index('id="pair"')]
    assert "resume" not in dash.lower() and 'id="dash-stop"' in dash
    css = (PHONE_WEB_DIR / "phone.css").read_text(encoding="utf-8")
    block = re.search(r"\.dash-stop \{([^}]*)\}", css).group(1)
    assert "background: #d62f2f" in block and "min-height: 72px" in block


def test_refresh_is_about_five_seconds_and_the_script_is_cached_offline():
    assert "REFRESH_MS = 5000" in (PHONE_WEB_DIR / "dashboard.js").read_text(encoding="utf-8")
    assert "/static/dashboard.js" in (PHONE_WEB_DIR / "sw.js").read_text(encoding="utf-8")

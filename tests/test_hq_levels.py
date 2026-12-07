"""HQ's live mic and echo chart on the WATCH tab (#923): the rules in dashboard/hq/hq-levels.js, run in node."""

import functools
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.hq_files import hq_js

ROOT = Path(__file__).resolve().parent.parent
HQ = ROOT / "dashboard" / "hq"
LEVELS_JS = HQ / "hq-levels.js"
GOOD = {"t": 1793885600.123, "mic": 0.02, "echo": 0.01, "threshold": 0.016, "room": 0.004, "state": "speaking"}


@functools.cache  # the harness output is the same for every test: run it once
def _out() -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("levels_harness.js")
    done = subprocess.run([node, str(harness), str(LEVELS_JS)],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def test_only_a_page_on_this_pc_gets_the_feeds_address():
    assert _out()["urls"] == ["ws://127.0.0.1:8765/levels", "ws://localhost:8765/levels", "ws://localhost:8765/levels",
                              None, None, None, None]


def test_only_frames_of_exactly_the_feeds_shape_are_kept():
    assert _out()["parsed"] == [GOOD, None, None, None, None, None, None, None, None]


def test_the_chart_keeps_the_last_30_seconds_and_a_cap():
    out = _out()
    assert out["kept"] == [31, 10_000, 40_000]
    assert out["capped"] == 1200
    assert out["top"] == [0.02, 0.3]
    bottom, full, over = out["y"]
    assert bottom == 104 and full == 4 and over == 4  # quiet at the bottom, louder than the top clipped to it


def test_on_this_pc_it_connects_once_and_retries_quietly_every_5_seconds():
    local = _out()["local"]
    assert local["urls"] == ["ws://127.0.0.1:8765/levels"]
    assert local["connecting"] == "Connecting to ARVEX…"
    assert local["down"] == "ARVEX not running"
    assert local["retries"] == [5000] and local["after"] == 2
    assert local["pending"] == [5000]  # one retry, however many close events


def test_it_only_connects_while_the_page_is_visible_and_closes_on_stop():
    local = _out()["local"]
    assert local["hiddenPending"] == 0 and local["hiddenRetries"] == [] and local["hiddenSockets"] == 2
    assert local["visibleSockets"] == 3
    assert local["frames"] == 1  # the frame with words in it was dropped
    assert local["live"].startswith("Live · speaking · mic 0.0200")
    assert local["stale"] == "Connected, waiting for levels…"
    assert local["closedWhenHidden"] is True
    assert local["closedOnStop"] is True and local["pendingAfterStop"] == 0 and local["socketsAfterStop"] == 4
    out = _out()
    assert out["hiddenStart"] == 0 and out["hiddenThenShown"] == ["ws://localhost:8765/levels"]


def test_the_tailnet_page_never_connects_and_says_why():
    assert _out()["tailnet"] == {"sockets": 0, "timers": 0, "text": "Open HQ on this PC to see the live levels."}


def test_the_page_loads_the_chart_and_hq_starts_it_only_on_watch():
    html = (HQ / "index.html").read_text(encoding="utf-8")
    assert html.index('src="hq-levels.js"') < html.index('src="hq.js"')
    js = hq_js()
    assert '<div id="lv-host"></div>' in (HQ / "hq-watch.js").read_text(encoding="utf-8")  # WATCH lives there (#1372)
    assert 'if(tab==="watch")HQ_LEVELS.start();else HQ_LEVELS.stop()' in js


def test_the_chart_talks_only_to_arvex_on_this_pc_and_never_writes_data_as_html():
    text = LEVELS_JS.read_text(encoding="utf-8")
    assert not re.search(r"https?://", text) and "ts.net" not in text
    assert text.count("new WebSocket(") == 1 and "new WebSocket(S.url)" in text
    assert "fetch(" not in text and "XMLHttpRequest" not in text
    assert ".send(" not in text  # read-only
    assert text.count("innerHTML") == 1  # the fixed card markup only; values go in with textContent

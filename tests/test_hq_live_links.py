"""HQ LIVE catches up with the old /office/ page (#1125): jump links to each section, exact numbers on the bars on
hover or tap, and the spend tiles to the cent. dashboard/hq/hq-live-links.js and hq-live-tips.js run in node."""

import functools
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.hq_files import hq_css

ROOT = Path(__file__).resolve().parent.parent
HQ = ROOT / "dashboard" / "hq"


@functools.cache  # the harness output is the same for every test: run it once
def _out() -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    done = subprocess.run([node, str(Path(__file__).with_name("hq_live_links_harness.js")), str(HQ)],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def test_a_jump_link_and_an_anchor_for_each_section_problems_included():
    out = _out()
    assert "problems" in out["sections"] and len(out["sections"]) == len(set(out["sections"]))
    for key in out["sections"]:
        assert f'href="#live-{key}"' in out["links"], key
    assert out["anchor"] == '<span class="lv-anchor" id="live-problems"></span>'


def test_every_section_in_the_page_has_its_anchor():
    live = (HQ / "hq-live.js").read_text(encoding="utf-8")
    for key in _out()["sections"]:
        assert f'liveAnchor("{key}")' in live, key


def test_only_known_sections_keep_live_open_and_tabs_still_win():
    got = {h: (section, tab) for h, section, tab in _out()["section"]}
    assert got["#live-problems"] == ("problems", "live")
    assert got["live-now"] == ("now", "live")
    assert got["#LIVE-Prs"] == ("prs", "live")
    for h in ("#live", "#live-", "#live-weather", "#live-problems<x>", "#map", "", None, "#live-problems/extra"):
        assert got[h] == (None, None), h
    assert _out()["tabsTaken"] == []  # no section's hash is a tab's, so /hq#live, #map ... open as before


def test_an_address_with_a_section_waits_for_the_data_then_scrolls_once():
    out = _out()
    assert out["beforeData"] == {"scrolled": [], "want": "problems"}
    assert out["afterData"] == {"scrolled": [["live-problems", "start"]], "want": None}
    assert out["reloadAgain"] == 1  # the 2-minute reload doesn't pull the page back
    assert out["otherHash"] == [1, None]


def test_bars_carry_their_exact_number_escaped():
    bars = _out()["bars"]
    assert 'data-tip="Wed 4: 52 PRs merged"' in bars and 'aria-label="Wed 4: 52 PRs merged"' in bars
    assert "<img" not in bars and "&lt;img src=x onerror=alert(1)&gt;" in bars
    assert "&lt;b&gt;5&lt;/b&gt;" in bars and "<b>5</b>" not in bars
    assert "height:100%" in bars and "height:2%" in bars  # "x" is drawn as nothing, never NaN
    assert "NaN" not in bars and " title=" not in bars  # one tip, not the browser's as well


def test_a_tap_shows_the_number_until_a_tap_elsewhere_and_a_mouse_sees_it_on_hover():
    out = _out()
    assert out["tap"]["text"] == "Wed 4: 52 PRs merged" and out["tap"]["display"] == "block"
    assert out["tap"]["cls"] == "hr-tip lv-tip"  # lv-tip: readable in the light theme too
    assert out["tap"]["left"] == "312px" and out["tap"]["top"] == "8px"  # kept on screen
    assert out["afterTouchLeave"] == "block"  # a finger lifting doesn't hide it
    assert out["tapElsewhere"] == "none"
    assert out["hover"] == ["Wed 4: 52 PRs merged", "block"] and out["mouseLeave"] == "none"
    assert out["otherTab"] == "none"


def test_the_tip_box_has_a_light_theme_look():
    # .hr-tip's dark box takes --ink, which the light theme makes dark: LIVE's box turns light with it
    assert "body.hq-light .lv-tip{background:rgba(255,255,255,.97)" in hq_css()


def test_spend_tiles_are_to_the_cent_and_never_nan():
    assert _out()["cents"] == ["US$272.50", "US$1,234.57", "US$0.00", "US$0.00", "US$0.00"]

"""#1367: HQ's JOBS tab reads an open log every 2 seconds (the list stays at 4), and its log panel goes full-screen."""

import functools
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HQ = ROOT / "dashboard" / "hq"


@functools.cache
def _run() -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    done = subprocess.run([node, str(Path(__file__).with_name("hq_jobs_live_harness.js")), str(HQ)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
    return json.loads(done.stdout)


def test_the_panel_has_labelled_expand_and_close_buttons():
    html = _run()["markup"]
    assert re.search(r'<button type="button"[^>]*id="jb-open" aria-label="Expand log" aria-expanded="false"', html)
    assert re.search(r'<button type="button"[^>]*id="jb-close" aria-label="Close full-screen log" hidden>Close<', html)


def test_expand_is_hidden_until_a_job_is_picked():
    assert _run()["openBeforePick"] is True


def test_with_no_log_open_the_list_refreshes_every_4_seconds():
    assert _run()["noLog"] == {"timer": 4000, "list": 1, "log": 0}


def test_an_open_log_is_read_every_2_seconds_and_the_list_every_4():
    out = _run()
    assert out["picked"] == {"timer": 2000, "list": 1, "log": 1}  # read at once, and the 2-second reads start now
    assert [t["timer"] for t in out["ticks"]] == [2000] * 4
    assert [t["log"] for t in out["ticks"]] == [2, 3, 4, 5]
    assert [t["list"] for t in out["ticks"]] == [1, 2, 2, 3]  # every other tick: 4 seconds


def test_a_finished_log_goes_back_to_the_lists_4_seconds():
    assert _run()["ended"] == {"timer": 4000, "list": 4, "log": 6, "ended": True}  # and isn't read again


def test_expand_and_close_by_click_and_keyboard():
    out = _run()
    assert out["escClosed"] is False  # Esc does nothing while the panel isn't full-screen
    opened = {"full": True, "cls": True, "view": True, "openHidden": True, "closeHidden": False, "expanded": "true",
              "focus": "jb-close"}
    assert {k: out["opened"][k] for k in opened} == opened
    assert out["otherKey"] is False
    shut = {"full": False, "cls": False, "view": False, "openHidden": False, "closeHidden": True, "expanded": "false",
            "focus": "jb-open"}
    assert out["escOpen"] is True and {k: out["afterEsc"][k] for k in shut} == shut
    assert {k: out["afterClose"][k] for k in shut} == shut


def test_tab_stays_inside_the_full_screen_panel():
    out = _run()
    # from Close: Tab, Tab, Shift+Tab, Shift+Tab never reach the list or the tab bar hidden behind the panel
    assert out["tabs"] == [[True, "jb-lines"], [True, "jb-close"], [True, "jb-lines"], [True, "jb-close"]]
    assert out["tabWhenShut"] is False


def test_leaving_the_tab_ends_full_screen_without_moving_focus():
    after = _run()["afterStop"]
    assert (after["full"], after["cls"], after["view"], after["focus"]) == (False, False, False, None)


def _z(css: str, start: str) -> int:
    rule = re.search(re.escape(start) + r"[^}]*", css)[0]
    return int(re.search(r"z-index:(\d+)", rule)[1])


def test_the_full_screen_panel_paints_over_the_tab_bar():
    # .view is position:fixed with a z-index, so it is a stacking layer: the panel's own z-index only counts inside
    # it, and the whole view has to go above #tabs, or the tab bar covers Close (review of #1891)
    hq = (HQ / "hq.css").read_text(encoding="utf-8")
    tabs, view = _z(hq, "#tabs{position:fixed"), _z(hq, ".view{position:fixed")
    lifted = _z((HQ / "hq-tabs.css").read_text(encoding="utf-8"), "#v-jobs.jb-on")
    assert view < tabs < lifted


def test_live_lines_keep_the_scroll_while_expanded():
    out = _run()
    assert out["opened"]["top"] == 600  # it was at the bottom when it opened
    assert out["liveAtBottom"]["top"] == out["liveAtBottom"]["height"]  # at the bottom: it follows the new lines
    assert out["liveScrolledUp"] == 100  # scrolled up to read: it stays there
    assert out["noJumpWhenFull"] is False  # picking a job while full-screen doesn't scroll the page under it


def test_the_full_screen_panel_fits_a_phone_and_a_desktop():
    css = (HQ / "hq-tabs.css").read_text(encoding="utf-8")
    full = re.search(r"#jb-log\.jb-full\{([^}]*)\}", css)[1]
    assert "position:fixed" in full and "inset:0" in full and "env(safe-area-inset-bottom)" in full
    # no horizontal page scroll at 375 or 1024 wide: the lines wrap inside the panel, which scrolls on its own
    lines = re.search(r"#jb-lines\{([^}]*)\}", css)[1]
    assert "white-space:pre-wrap" in lines and "overflow-wrap:anywhere" in lines and "overflow:auto" in lines
    assert "max-height:none" in re.search(r"#jb-log\.jb-full #jb-lines\{([^}]*)\}", css)[1]
    assert "min-width:0" in re.search(r"\.jb-lbar h5\{([^}]*)\}", css)[1]  # a long title can't push the buttons out

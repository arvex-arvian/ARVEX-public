"""Screen-look themes on HQ opened on this PC (#1239): dashboard/hq/hq-theme.js in node, fed ARVEX's own messages."""

import functools
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex import themes

ROOT = Path(__file__).resolve().parent.parent
HQ = ROOT / "dashboard" / "hq"


@functools.cache  # the harness output is the same for every test: run it once
def _out(tmp: str) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    messages = Path(tmp) / "messages.json"
    messages.write_text(json.dumps({"themes": [themes.message(t) for t in themes.THEMES],
                                    "off": themes.message(None)}), encoding="utf-8")
    done = subprocess.run([node, str(Path(__file__).with_name("hq_theme_harness.js")), str(HQ / "hq-theme.js"),
                           str(HQ / "hq-levels.js"), str(messages)],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


@pytest.fixture
def out(tmp_path_factory) -> dict:
    return _out(str(tmp_path_factory.getbasetemp()))


def test_each_theme_recolours_the_accents_from_its_own_palette(out):
    assert len(out["applied"]) == len(themes.THEMES) == 4
    for theme, done in zip(themes.THEMES, out["applied"], strict=True):
        p = theme.palette
        assert done["ok"] is True and done["styles"] == 1  # one style element, replaced on each change
        assert f"--cy:{p['listen']};--gold:{p['secondary']}" in done["css"]
        assert f"--bg2:{p['background']}" in done["css"]


def test_the_theme_shows_only_in_the_dark_look_so_the_light_button_still_works(out):
    for done in out["applied"]:
        accents, background = done["css"].split("\n")
        assert "--bg" not in accents
        assert background.startswith("body:not(.hq-light){--bg1:#")
        selectors = accents.split("{")[0].split(",")
        assert selectors == [f"body:not(.hq-light) {s}" for s in ("#v-cards", "#v-gallery", ".mp", "#panel")]


def test_hq_on_this_pc_opens_its_theme_socket_on_load_whatever_tab_is_open(out):
    assert out["beforeLoad"] == 0  # only once every script (and levelsUrl) has loaded
    assert out["linkUrl"] == "ws://127.0.0.1:8765/levels?only=theme"
    assert out["linkTheme"] is True and out["linkOff"] is None


def test_the_theme_socket_retries_every_15_s_and_only_while_hq_is_in_view(out):
    assert out["linkRetry"] == [[15000], 1]
    assert out["linkRetryOnce"] == 1
    assert out["hiddenNothing"] == [0, 0]
    assert out["visibleAgain"] == 1


def test_hq_on_the_tailnet_opens_no_theme_socket(out):
    assert out["tailnet"] == [0, 0]


def test_theme_off_removes_every_override_so_todays_colours_come_back_exactly(out):
    assert out["offOk"] is True
    assert out["afterOff"] == [None, 0]
    assert out["offAgain"] == [True, None]  # off when no theme is on is fine too


def test_a_palette_that_isnt_8_lower_case_hex_colours_changes_nothing(out):
    assert out["badPalettes"] == [False] * 7
    assert out["badMessages"] == [False] * 5
    assert out["unchanged"] is True


def test_the_page_background_mixes_20_percent_toward_the_secondary_colour(out):
    assert out["mix"] == ["#333333", "#0a3c2c", "#123456"]


def test_the_levels_socket_hands_theme_messages_over_and_still_charts_frames(out):
    assert out["socketFrame"] == [1, None]
    assert out["socketTheme"] == [1, True]  # the theme message isn't counted as a frame
    assert out["socketOff"] is None


def test_hq_loads_the_theme_script_before_the_levels_feed():
    html = (HQ / "index.html").read_text(encoding="utf-8")
    assert html.index('<script src="hq-theme.js" defer>') < html.index('<script src="hq-levels.js" defer>')


def test_ink_and_warning_colours_are_never_themed():
    js = (HQ / "hq-theme.js").read_text(encoding="utf-8")
    for name in ("--ink", "--dim", "--panel", "--wait", "--deep"):
        assert f"{name}:" not in js

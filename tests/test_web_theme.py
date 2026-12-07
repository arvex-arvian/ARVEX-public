"""Screen-look themes on the face page (#1239): every face design takes a palette and eases to it, null brings
back exactly today's colours, a bad palette changes nothing, and the ?demo&theme= preview recolours the page.

The designs run in node with a no-op canvas (tests/face_theme_harness.js); web/app-theme.js runs with a fake body
(tests/app_theme_harness.js); the whole page runs in tests/app_js_harness.js.
"""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from .web_files import WEB_DIR, web_parts

TESTS = Path(__file__).resolve().parent
DESIGNS = ["contour", "hologram", "jarvis", "lifelike"]
GREEN = {"primary": [31, 140, 240], "secondary": [34, 230, 160], "listen": [77, 255, 196], "think": [255, 176, 74],
         "speak": [60, 180, 255], "core": [46, 232, 154], "glow": [122, 255, 217], "background": [4, 18, 15]}
# Which palette slot each design's colour takes (the ui-designer's table on #1239).
SLOTS = {
    "contour": {"idle": "primary", "listening": "listen", "thinking": "think", "speaking": "speak", "core": "core",
                "coreHot": "glow", "vein": "glow", "blue": "primary", "gold": "secondary", "background": "background",
                "tvIdle": "primary", "glBlue": "primary", "glGold": "secondary"},
    "hologram": {"idle": "primary", "listening": "listen", "thinking": "think", "speaking": "speak", "rim": "glow"},
    "jarvis": {"idle": "primary", "listening": "listen", "thinking": "think", "speaking": "speak", "eye": "glow",
               "eyeThinking": "think"},
    "lifelike": {"idle": "primary", "listening": "listen", "thinking": "think", "speaking": "speak", "iris": "glow",
                 "background": "background", "bgShown": "background"},
}


def node_json(*args: str) -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    done = subprocess.run([node, *args], capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def designs(reduced: bool) -> dict:
    parts = [*web_parts("face.js"), WEB_DIR / "head.js", *web_parts("face-lifelike.js"), WEB_DIR / "face-hologram.js",
             *web_parts("face-jarvis.js")]
    return node_json(str(TESTS / "face_theme_harness.js"), "1" if reduced else "0", *map(str, parts))


@pytest.fixture(scope="module")
def eased():
    return designs(reduced=False)


@pytest.fixture(scope="module")
def reduced():
    return designs(reduced=True)


@pytest.mark.parametrize("design", DESIGNS)
def test_every_design_takes_each_palette_slot(eased, design):
    themed = eased[design]["themed"]  # 1 s after the theme came: the target asked for "within 1 s"
    for name, slot in SLOTS[design].items():
        assert themed[name] == pytest.approx(GREEN[slot], abs=0.5), (design, name)


@pytest.mark.parametrize("design", DESIGNS)
def test_the_theme_eases_in_like_a_state_change(eased, design):
    r = eased[design]
    assert r["atOnce"] == r["today"]  # nothing jumps on the frame it arrives
    assert r["halfway"]["idle"] not in (r["today"]["idle"], GREEN["primary"])  # on its way back after 0.1 s


@pytest.mark.parametrize("design", DESIGNS)
def test_theme_off_brings_back_exactly_todays_colours(eased, design):
    # An eased colour stops a hair short of its target unless it lands exactly, and |0 then draws 239 for 240.
    # `drawn` is the state colour's own ease, which already stops short after any state change today.
    off, today = dict(eased[design]["off"]), dict(eased[design]["today"])
    assert off.pop("drawn") == pytest.approx(today.pop("drawn"), abs=0.01)
    assert off == today


@pytest.mark.parametrize("design", DESIGNS)
def test_states_still_change_colour_under_a_theme(eased, design):
    assert eased[design]["listening"]["drawn"] == pytest.approx(GREEN["listen"], abs=1)


@pytest.mark.parametrize("design", DESIGNS)
def test_a_design_shown_mid_theme_gets_it_at_once(eased, design):
    # One frame later, everything it draws with, the WebGL mountains' copies and lifelike's background too:
    # an instant change once left the contour's WebGL mountains on the old colours for good.
    for name, slot in SLOTS[design].items():
        assert eased[design]["instant"][name] == GREEN[slot], (design, name)


@pytest.mark.parametrize("design", DESIGNS)
def test_reduced_motion_swaps_the_colours_at_once(reduced, design):
    at_once = reduced[design]["atOnce"]  # before any frame: lifelike repaints its background on the next one
    for name, slot in SLOTS[design].items():
        if name != "bgShown":
            assert at_once[name] == GREEN[slot], (design, name)


@pytest.mark.parametrize("page", ["index.html", "phone/index.html"])
def test_pages_with_the_3d_designs_load_the_palette_helper_first(page):
    # head.js's themed() uses window.ArvexPalette from face-tokens.js; without it the 3D designs fail to build.
    html = (WEB_DIR / page).read_text(encoding="utf-8")
    assert 0 <= html.index("/face-tokens.js\"") < html.index("/head.js\"")


def test_the_shared_default_colours_are_never_changed(eased):
    # head.js's STATES and the contour's saved defaults are what "theme off" returns to.
    assert eased["sharedAfter"] == eased["sharedBefore"]


def test_a_palette_reaches_the_page_accents_and_the_face():
    out = node_json(str(TESTS / "app_theme_harness.js"), str(WEB_DIR / "app-theme.js"))
    assert out["good"] == {"ok": True, "face": GREEN, "css": {
        "--accent": "#1f8cf0", "--accent-listen": "#4dffc4", "--accent-think": "#ffb04a",
        "--accent-speak": "#3cb4ff", "--bg": "#04120f"}}
    assert out["off"] == {"ok": True, "face": None, "css": {}}


@pytest.mark.parametrize("case", ["missingSlot", "upperCase", "named", "injected", "shortHex", "notObject", "missing"])
def test_a_bad_palette_changes_nothing(case):
    out = node_json(str(TESTS / "app_theme_harness.js"), str(WEB_DIR / "app-theme.js"))
    assert out[case] == {"ok": False, "face": "untouched", "css": out["good"]["css"]}
    assert out["warned"] == 7


def test_text_warnings_and_confirm_colours_are_never_themed():
    code = (WEB_DIR / "app-theme.js").read_text(encoding="utf-8")
    themed = set(re.findall(r'\["(--[\w-]+)"', code))
    assert themed == {"--accent", "--accent-listen", "--accent-think", "--accent-speak", "--bg"}
    css = (WEB_DIR / "theme.css").read_text(encoding="utf-8")
    assert "prefers-reduced-motion" in css and "transition: none" in css


def test_idle_state_accent_follows_the_body_theme_and_the_tv_rule_fades_it():
    css = (WEB_DIR / "theme.css").read_text(encoding="utf-8")
    assert re.search(r"\nbody \{[^}]*--state-accent: var\(--accent\);", css)  # :root's value would stay cyan
    layout = (WEB_DIR / "layout.css").read_text(encoding="utf-8")
    tv = re.search(r'body\[data-layout="tv"\] \{[^}]*?(transition:[^;]*;)', layout, re.S)
    theme_vars = ("--bg", "--accent ", "--accent-listen", "--accent-think", "--accent-speak")
    assert tv and all(v in tv.group(1) for v in theme_vars)
    assert "--theme-fade: 0ms" in css  # reduced motion reaches the TV rule too


def run_page(query: str) -> dict:
    return node_json(str(TESTS / "app_js_harness.js"), query, *map(str, web_parts("app.js")))


def test_the_demo_preview_shows_a_theme_and_a_new_face_keeps_it():
    out = run_page("?state=speaking&theme=burgundy-gold")
    assert out["themeVars"]["--accent"] == "#d8445f" and out["themeVars"]["--bg"] == "#14050b"
    assert out["palettes"][-1] == {"design": "lifelike", "primary": [216, 68, 95], "instant": True}  # V, mid-theme
    assert {"design": "contour", "primary": [216, 68, 95], "instant": False} in out["palettes"]


def test_an_unknown_preview_theme_keeps_todays_look():
    out = run_page("?state=idle&theme=pink")
    assert out["themeVars"] == {}
    assert all(p["primary"] is None for p in out["palettes"])  # only "no theme" reached the designs


def test_the_preview_palettes_match_the_ui_designers_table():
    demo = (WEB_DIR / "app-demo.js").read_text(encoding="utf-8")
    rows = dict(re.findall(r'"([\w-]+)":\s+\[((?:"#[0-9a-f]{6}",?\s*){8})\]', demo))
    assert set(rows) == {"blue-green", "blue-purple", "burgundy-gold", "white-rose"}
    green = re.findall(r"#[0-9a-f]{6}", rows["blue-green"])
    slots = ["primary", "secondary", "listen", "think", "speak", "core", "glow", "background"]
    assert green == ["#" + "".join(f"{c:02x}" for c in GREEN[slot]) for slot in slots]


def test_the_backends_theme_message_recolours_and_off_clears_it_and_e_asks_for_the_next():
    out = run_page("")  # connected to a (fake) backend
    assert out["theme"]["vars"]["--accent"] == "#8a93a6" and out["theme"]["primary"] == [138, 147, 166]
    assert out["themeOff"] == {"vars": {}, "primary": None}  # null: today's look again
    assert {"type": "ask", "text": "next theme"} in out["sent"]  # key E, the same words as by voice

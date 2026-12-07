"""The face's TV layout (#83): web/layout.js driven in node by tests/layout_harness.js, and how the page wires it."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.server import WEB_DIR

from .web_files import web_text


def run(**scenario):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("layout_harness.js")
    done = subprocess.run([node, str(harness), str(WEB_DIR / "layout.js"), json.dumps(scenario)],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def tv(switched=False):
    return {"type": "layout", "layout": "tv", "switched": switched}


def desk(switched=False):
    return {"type": "layout", "layout": "desk", "switched": switched}


def test_the_face_starts_in_desk_until_arvex_says_otherwise():
    out = run(steps=[])
    assert out["layout"] == out["body"] == out["first"] == "desk"
    assert run(steps=[["apply", tv()]])["body"] == "tv"  # ARVEX_FACE_LAYOUT=tv, told when the face connects


def test_the_url_beats_the_setting_but_not_a_switch_dilshan_asked_for():
    out = run(url="tv", steps=[["apply", desk()], ["apply", desk(switched=True)]])
    assert out["first"] == "tv" and out["after"] == ["tv", "desk"]
    out = run(url="desk", steps=[["apply", tv()], ["apply", tv(switched=True)]])
    assert out["first"] == "desk" and out["after"] == ["desk", "tv"]


@pytest.mark.parametrize("url", ["big", "TV", "", "constructor", "__proto__"])
def test_an_unknown_url_value_is_ignored(url):
    out = run(url=url, steps=[["apply", tv()]])
    assert out["first"] == "desk" and out["layout"] == "tv"  # the setting still applies


@pytest.mark.parametrize("value", ["big", None, 1, ["tv"], "constructor", "toString"])
def test_an_unknown_layout_from_arvex_is_ignored(value):
    out = run(steps=[["apply", {"type": "layout", "layout": value, "switched": True}], ["apply", None]])
    assert out["after"] == ["desk", "desk"] and out["changes"] == ["desk"]


def test_d_switches_at_once_and_tells_arvex():
    out = run(steps=[["toggle"], ["toggle"]])
    assert out["after"] == ["tv", "desk"]
    assert out["sent"] == [{"type": "layout", "layout": "tv"}, {"type": "layout", "layout": "desk"}]
    assert out["changes"] == ["desk", "tv", "desk"]


def test_a_switch_fades_the_text_in_but_never_flashes_a_hidden_part():
    out = run(faded=[1, 0, 0.8], steps=[["apply", tv()]])
    assert [(a["i"], a["frames"], a["duration"]) for a in out["animated"]] == [
        (0, [{"opacity": 0}, {"opacity": "1"}], 250), (2, [{"opacity": 0}, {"opacity": "0.8"}], 250)]
    assert run(faded=[1], steps=[])["animated"] == []  # the first layout shows without a fade
    assert run(faded=[1], steps=[["apply", desk()]])["animated"] == []  # nothing changed, nothing fades


def test_the_halo_gets_the_levels_only_in_tv_and_only_when_they_move():
    assert run(steps=[["mic", 0.5], ["speech", 0.7]])["writes"] == []  # desk does no extra work
    out = run(steps=[["apply", tv()], ["speech", 0.5], ["speech", 0.505], ["speech", 0.7], ["mic", 3],
                     ["mic", "x"], ["speech", -1]])
    assert out["writes"] == [["--speech", "0.50"], ["--speech", "0.70"], ["--mic", "1.00"], ["--mic", "0.00"],
                             ["--speech", "0.00"]]


def test_the_levels_are_written_afresh_after_a_switch():
    out = run(steps=[["apply", tv()], ["speech", 0.5], ["toggle"], ["toggle"], ["speech", 0.5]])
    assert out["writes"] == [["--speech", "0.50"], ["--speech", "0.50"]]


# --- the page ------------------------------------------------------------------------------------

def read(name):
    return web_text(name)  # a split file (app.js, style.css) as all its parts


def test_the_page_loads_the_layout_and_has_the_halo():
    html = read("index.html")
    assert "/static/layout.js" in html and "/static/layout.css" in html
    assert html.index("/static/layout.js") < html.index("/static/app.js")
    assert 'id="state-halo"' in html and 'class="state-scan"' in html


def test_app_wires_the_layout_message_the_d_key_and_the_levels():
    js = read("app.js")
    assert 'case "layout":' in js and "layout.apply(msg)" in js
    assert 'e.key === "d" || e.key === "D"' in js and "layout.toggle()" in js
    assert 'params.get("layout")' in js
    assert "layout.mic(v)" in js and "layout.speech(v)" in js
    assert 'e.key === "l" || e.key === "L"' in js  # L stays "learn my voice"


def test_desk_sizes_are_unchanged_tokens():
    """Each desk size became a token with exactly the value the rule had before, so desk looks the same."""
    css = {name: read(name) for name in ("style.css", "list-card.css", "confirm-card.css", "call-card.css")}
    desk = {
        "style.css": {"--hud-pad": "clamp(16px, 3vw, 40px)", "--line-arvex": "clamp(16px, 1.5vw, 22px)",
                      "--line-user": "clamp(13px, 1.1vw, 16px)", "--status-size": "13px", "--status-track": "0.45em",
                      "--clock-size": "16px", "--meta-size": "12px", "--toast-size": "14px",
                      "--toast-width": "min(640px, 92vw)", "--caption-go": "clamp(30px, 4.4vw, 60px)",
                      "--timer-label": "13px", "--timer-label-width": "180px", "--timer-chip": "16px"},
        "list-card.css": {"--card-label": "14px", "--card-more": "18px"},
        "confirm-card.css": {"--confirm-pad": "18px 22px 16px", "--confirm-label": "14px", "--confirm-outcome": "20px",
                             "--confirm-btn": "18px", "--confirm-secs": "16px"},
        "call-card.css": {"--call-note": "16px", "--call-hangup-size": "20px"},
    }
    for name, tokens in desk.items():
        for token, value in tokens.items():
            assert f"{token}: {value};" in css[name], (name, token)
            assert f"var({token})" in css[name], (name, token)


def tv_tokens():
    block = re.search(r'body\[data-layout="tv"\] \{(.*?)\n\}', read("layout.css"), re.S).group(1)
    return dict(re.findall(r"(--[\w-]+):\s*([^;]+);", block))


@pytest.mark.parametrize("token", ["--line-arvex", "--line-user"])
def test_spoken_text_is_never_under_a_thirtieth_of_the_screen_height(token):
    value = tv_tokens()[token]
    assert value.endswith("vh") and float(value[:-2]) >= 100 / 30


@pytest.mark.parametrize("token, desk_px", [  # desk_px: the desk size at 1920x1080
    ("--line-arvex", 22), ("--line-user", 16), ("--status-size", 13), ("--caption-go", 60), ("--timer-size", 108),
    ("--timer-label", 13), ("--card-title", 34.6), ("--card-row", 26.9), ("--confirm-size", 38.4),
    ("--call-chip-size", 18.2), ("--toast-size", 14)])
def test_tv_sizes_are_about_twice_the_desk_ones_at_1080p(token, desk_px):
    value = tv_tokens()[token]
    unit = "vmin" if value.endswith("vmin") else "vh"
    px = float(value[: -len(unit)]) * 1080 / 100
    assert px >= 1.75 * desk_px, (token, px)


def test_tv_hides_the_key_hints_and_keeps_the_state_word():
    css = read("layout.css")
    assert 'body[data-layout="tv"] .keys' in css and "display: none" in css
    assert 'body[data-layout="tv"] .status { opacity: 0.9 !important; }' in css
    assert "prefers-reduced-motion" in css

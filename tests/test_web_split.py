"""The face page's split files (#1780): every part stays small, the pages load every part in order, and app.js
still works as one page once its parts are put back together (run in node with a fake DOM: app_js_harness.js)."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from arvex.phone import FACE_FILES, PHONE_WEB_DIR

from .web_files import PARTS, WEB_DIR, web_parts

PAGE = (WEB_DIR / "index.html").read_text(encoding="utf-8")


def run_app(query):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("app_js_harness.js")
    done = subprocess.run([node, str(harness), query, *map(str, web_parts("app.js"))],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def test_the_parts_drive_the_page_from_backend_messages_and_keys():
    out = run_app("")
    assert out["sent"][0] == {"type": "face_shown", "face": "contour"}  # told on connect
    assert out["listening"] == {"state": "listening", "status": "Listening", "caption": "Go ahead", "shown": True}
    assert out["captionAfterTalk"] is False  # the level hides "Go ahead"
    assert out["timers"] == {"hidden": False, "count": 1}
    assert {"type": "ask", "text": "stop the stopwatch"} in out["sent"]  # S sees the timers part's list
    assert out["face"] == {"design": "lifelike", "body": "lifelike"} and "destroy contour" in out["calls"]
    assert out["capture"] == "Looking through your camera"
    assert out["fpsShown"] is True  # P
    assert out["reloaded"] == 1  # a new build reloads the page
    assert out["lastUser"] == "what time is it"
    assert "tvBoard.handle" in out["calls"] and "tvBoard.key a" in out["calls"]  # the TV's alert cards (#84)
    assert out["alertState"] == "listening"


def test_a_dropped_link_resets_the_cards_and_shows_offline():
    out = run_app("")
    assert out["offline"] == {"link": "Offline", "status": "Reconnecting to ARVEX"}
    for call in ("confirmCard.reset", "enrol.close", "listCard.hide", "callCard.hide", "notesSign.set",
                 "tvBoard.reset"):
        assert call in out["calls"]


@pytest.mark.parametrize("name, design", [("face-jarvis.js", "jarvis"), ("face-lifelike.js", "lifelike")])
def test_a_split_face_design_still_draws_every_state(name, design):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("face_draw_harness.js")
    # face-tokens.js first, as on every page: it makes window.ArvexPalette, which the themed designs use (#1239).
    shared = [WEB_DIR / "face-tokens.js", WEB_DIR / "head.js"]
    done = subprocess.run([node, str(harness), design, *map(str, shared), *map(str, web_parts(name))],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {"drawn": ["idle", "listening", "thinking", "speaking"]}


def test_the_demo_preview_runs_without_a_backend():
    out = run_app("?state=thinking")
    assert out == {**out, "demo": True, "state": "thinking", "status": "Thinking", "link": "Online"}


@pytest.mark.parametrize("name", sorted(PARTS))
def test_every_part_is_under_200_lines(name):
    for path in web_parts(name):
        lines = len(path.read_text(encoding="utf-8").splitlines())
        assert lines < 200, f"{path.name} has {lines} lines"


@pytest.mark.parametrize("name", sorted(PARTS))
def test_the_face_page_loads_every_part_in_order(name):
    at = [PAGE.index(f'"/static/{path.name}"') for path in web_parts(name)]
    assert at == sorted(at), name


def test_the_style_parts_come_straight_after_style_css_so_the_cascade_is_unchanged():
    sheets = re.findall(r'<link rel="stylesheet" href="/static/([^"]+)">', PAGE)
    assert sheets[:len(PARTS["style.css"])] == PARTS["style.css"]


def test_app_js_only_uses_parts_the_page_loads_before_it():
    app = (WEB_DIR / "app.js").read_text(encoding="utf-8")
    used = set(re.findall(r"window\.ArvexApp\.(\w+)\.create", app))
    defined = {}
    for path in web_parts("app.js")[:-1]:
        for name in re.findall(r"\(window\.ArvexApp = window\.ArvexApp \|\| \{\}\)\.(\w+) = \{ create \}",
                               path.read_text(encoding="utf-8")):
            defined[name] = path.name
    assert used and used == set(defined)


def test_the_phone_serves_and_loads_the_face_designs_parts_before_the_designs():
    phone = (PHONE_WEB_DIR / "index.html").read_text(encoding="utf-8")
    for name in ("face-jarvis.js", "face-lifelike.js", "face.js"):
        parts = [path.name for path in web_parts(name)]
        assert all(part in FACE_FILES and (WEB_DIR / part).is_file() for part in parts)  # else /face/... is a 404
        at = [phone.index(f'"/face/{part}"') for part in parts]
        assert at == sorted(at), name


def test_the_side_screens_load_the_contour_faces_parts_in_order():
    screen = (WEB_DIR / "screen.html").read_text(encoding="utf-8")
    at = [screen.index(f'"/static/{path.name}"') for path in web_parts("face.js")]
    assert at == sorted(at)
    assert screen.index('"/static/particles-gl.js"') < at[0] and at[-1] < screen.index('"/static/screen.js"')


def test_the_contour_face_parts_share_one_namespace_made_by_the_first():
    parts = web_parts("face.js")
    first = parts[0].read_text(encoding="utf-8")
    assert "window.ArvexContour = {" in first
    for path in parts[1:]:  # each later part reads it, and only the first one makes it
        text = path.read_text(encoding="utf-8")
        assert "const F = window.ArvexContour;" in text and "window.ArvexContour = " not in text, path.name


def test_the_contour_face_runs_from_its_parts_alone():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    # No WebGL (the phone page loads no particles-gl.js) and no window trail: the 2D face still builds and draws.
    script = (
        "const calls = [];"
        "const ctx = new Proxy({}, { get: (_, k) => k === 'measureText' ? () => ({ width: 1 })"
        "  : k.startsWith('create') ? () => ({ addColorStop() {} }) : (...a) => calls.push(k), set: () => true });"
        "Object.assign(globalThis, { window: globalThis, innerWidth: 800, innerHeight: 600, devicePixelRatio: 1,"
        "  location: { search: '' }, matchMedia: () => ({ matches: false }), addEventListener() {},"
        "  document: { hidden: false, createElement: () => ({ getContext: () => ctx }) },"
        "  requestAnimationFrame: () => 0 });"
        "process.argv.slice(1).forEach((part) => require(part));"
        "const face = new window.ArvexFaces.contour({ clientWidth: 800, clientHeight: 600, getContext: () => ctx });"
        "let now = 1e6;"
        "for (const s of ['idle', 'listening', 'thinking', 'speaking']) { face.setState(s); face.frame(now += 100); }"
        "console.log(JSON.stringify({ calls: calls.length, keys: Object.keys(window.ArvexFace.prototype),"
        "  methods: ['draw', 'update', 'pace', 'drawLandscape', 'bloom', 'windowMoved'].every("
        "    (m) => typeof face[m] === 'function') }));"
    )
    done = subprocess.run([node, "-e", script, *map(str, web_parts("face.js"))],
                          capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout)
    assert out["methods"] and out["calls"] > 1000  # every state drew a frame
    assert out["keys"] == []  # the parts' methods stay non-enumerable, as when they were written in the class

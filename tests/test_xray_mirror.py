"""X-ray mirror (#1931), prototype stage: the geometry file is there, pure (no camera, no network), and names the
bones a hand really has. The numbers are checked by running xray.js under node (skipped where node is missing)."""

import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

FOLDER = Path(__file__).resolve().parents[1] / "prototypes" / "xray-mirror"

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")


def _run_node(script: str) -> dict:
    """Load xray.js, run `script` (which prints one JSON line) and return it parsed."""
    source = "require(process.argv[1]); const xray = globalThis.xray; " + script
    out = subprocess.run(
        ["node", "-e", source, str(FOLDER / "xray.js")],
        capture_output=True, text=True, timeout=30, check=True,
    )
    return json.loads(out.stdout)


def test_geometry_is_pure_and_names_the_bones():
    js = (FOLDER / "xray.js").read_text(encoding="utf-8")
    for never in ("getUserMedia", "fetch(", "XMLHttpRequest", "import(", "localStorage"):
        assert never not in js
    for bone in ("metacarpal", "proximal phalanx", "middle phalanx", "distal phalanx"):
        assert bone in js
    assert "handBones" in js and "skullBox" in js


def test_the_readme_keeps_the_camera_and_licence_rules():
    readme = (FOLDER / "README.md").read_text(encoding="utf-8")
    assert "camera starts only from it" in readme and "CC BY-SA" in readme


def test_the_overlay_page_draws_test_points_and_never_starts_a_camera():
    """#2190: the page draws made-up points; the camera button is there but disabled until the camera step."""
    page = (FOLDER / "index.html").read_text(encoding="utf-8")
    for script in ("xray.js", "xray-draw.js", "test-points.js"):
        assert f'<script src="{script}"></script>' in page
        js = (FOLDER / script).read_text(encoding="utf-8")
        for never in ("getUserMedia", "fetch(", "XMLHttpRequest", "import(", "localStorage", "http"):
            assert never not in js, (script, never)
    assert "getUserMedia" not in page and "http" not in page
    assert '<button id="camera" disabled' in page
    assert "canvas.dataset.bones" in page and "canvas.dataset.skull" in page  # what headless Chrome checks


def test_the_drawing_mirrors_and_the_test_hand_has_every_point():
    draw = (FOLDER / "xray-draw.js").read_text(encoding="utf-8")
    assert "(1 - p[0]) * w" in draw  # a mirror: left and right swap
    points = (FOLDER / "test-points.js").read_text(encoding="utf-8")
    hand = points.split("const hand = [")[1].split("];")[0]
    assert hand.count("[") == 21


def _run_draw(script: str) -> dict:
    """Load the page's three scripts with a stub canvas `ctx` that records every coordinate it is given."""
    files = [str(FOLDER / name) for name in ("xray.js", "xray-draw.js", "test-points.js")]
    source = (
        "for (const f of process.argv.slice(1)) require(f);"
        "const seen = []; const ctx = new Proxy({}, {get: (t, k) => k in t ? t[k]"
        " : (...a) => { seen.push(...a.filter((v) => typeof v === 'number')); }});"
        "const scene = globalThis.xrayTestScene;"
        " const draw = (s) => globalThis.xrayDraw.drawScene(ctx, s, 640, 480);"
        + script
    )
    out = subprocess.run(["node", "-e", source, *files], capture_output=True, text=True, timeout=30, check=True)
    return json.loads(out.stdout)


@needs_node
def test_draw_scene_draws_the_test_points_with_pairs_or_mediapipe_objects():
    """#2190: what headless Chrome checks, run under node: 19 bones and a skull, with no NaN coordinates."""
    got = _run_draw(
        "const obj = (p) => ({x: p[0], y: p[1], z: 0});"
        "const pairs = draw(scene); const pairsOk = seen.every(Number.isFinite); seen.length = 0;"
        "const objects = draw({hands: scene.hands.map((h) => h.map(obj)), face: scene.face.map(obj)});"
        "const objectsOk = seen.every(Number.isFinite);"
        "console.log(JSON.stringify({pairs, objects, finite: [pairsOk, objectsOk], n: seen.length}));"
    )
    assert got["pairs"] == {"bones": 19, "skull": True}
    assert got["objects"] == {"bones": 19, "skull": True}
    assert got["finite"] == [True, True] and got["n"] > 0


@needs_node
def test_draw_scene_skips_a_partial_hand_and_a_missing_face():
    got = _run_draw(
        "console.log(JSON.stringify({short: draw({hands: [scene.hands[0].slice(0, 9)], face: null}),"
        " empty: draw({hands: [[]]}), none: draw({})}));"
    )
    assert got == {
        "short": {"bones": 0, "skull": False},
        "empty": {"bones": 0, "skull": False},
        "none": {"bones": 0, "skull": False},
    }


@needs_node
def test_hand_has_19_bones_and_thumb_has_no_middle_phalanx():
    got = _run_node(
        "const p = Array.from({length: 21}, (_, i) => ({x: i, y: i * 2, z: 0}));"
        "console.log(JSON.stringify({bones: xray.handBones(p), none: [xray.handBones(null), xray.handBones([])]}));"
    )
    bones = got["bones"]
    assert len(bones) == 19 and got["none"] == [[], []]
    thumb = [b["bone"] for b in bones if b["finger"] == "thumb"]
    assert thumb == ["metacarpal", "proximal phalanx", "distal phalanx"]
    assert bones[0]["a"] == [1, 2] and bones[0]["b"] == [2, 4]  # {x, y} objects come out as [x, y]
    index = [b for b in bones if b["finger"] == "index"]
    assert [b["bone"] for b in index][0] == "metacarpal" and index[0]["a"] == [0, 0]  # wrist to knuckle


@needs_node
def test_skull_box_level_tilted_and_missing():
    got = _run_node(
        "const f = (l, r) => { const a = Array.from({length: 478}, () => ({x: 0, y: 0}));"
        " a[33] = l; a[263] = r; a[10] = {x: 0.5, y: 0.2}; a[152] = {x: 0.5, y: 0.8}; return a; };"
        "console.log(JSON.stringify({level: xray.skullBox(f({x: 0.4, y: 0.4}, {x: 0.6, y: 0.4})),"
        " tilted: xray.skullBox(f({x: 0.4, y: 0.4}, {x: 0.5, y: 0.5})),"
        " none: [xray.skullBox(null), xray.skullBox(new Array(263).fill({x: 0, y: 0}))]}));"
    )
    level = got["level"]
    assert level["tilt"] == 0 and level["cx"] == pytest.approx(0.5)
    assert level["width"] == pytest.approx(0.2 * 2.1) and level["height"] == pytest.approx(0.6 * 1.25)
    assert got["tilted"]["tilt"] == pytest.approx(math.pi / 4)
    assert got["none"] == [None, None]

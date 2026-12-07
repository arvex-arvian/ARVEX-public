import re

import pytest
from aiohttp.test_utils import TestClient, TestServer

from arvex.hub import UIHub
from arvex.server import WEB_DIR, create_app

from .web_files import web_parts, web_text

ASSETS = ["particles-gl.js", "notes-sign.js", "notes-sign.css", "confirm-card.js",
          "confirm-card.css", "face.js", "head.js", "face-lifelike.js",
          "face-hologram.js", "face-jarvis.js", "app.js", "style.css"]
SCREEN_ASSETS = ["screen.html", "screen.js", "screen.css", "icon.svg"]


@pytest.mark.parametrize("name", ASSETS)
async def test_face_assets_are_served(name):
    assert (WEB_DIR / name).is_file()
    async with TestClient(TestServer(create_app(UIHub()))) as client:
        response = await client.get(f"/static/{name}")
        assert response.status == 200
        assert response.headers["Cache-Control"] == "no-cache"  # a restart after an update serves new files


async def test_page_loads_the_face_scripts():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    for name in ASSETS:
        assert f"/static/{name}" in html


def test_page_has_the_caption_overlay():
    html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    assert 'id="caption"' in html
    app = web_text("app.js")
    assert "Go ahead" in app
    assert 'showCaption("opening"' not in app  # Dilshan asked for no "Opening humanoid view" line


def test_face_reloads_when_arvex_restarts_with_a_new_build():
    js = web_text("app.js")
    assert "msg.build !== build" in js and "location.reload()" in js


async def test_hello_names_the_face_design():
    async with TestClient(TestServer(create_app(UIHub(), face="hologram"))) as client:
        ws = await client.ws_connect("/ws")
        assert (await ws.receive_json())["face"] == "hologram"
        await ws.close()


def test_face_designs_can_be_switched():
    js = web_text("app.js")
    assert "window.ArvexFaces" in js and 'params.get("face")' in js and "face.next()" in js
    # Only the designs' own names count, so ?face=constructor can't break the page.
    assert "const built = (name) => Boolean(designClass(name));" in js
    assert 'case "face":' in js  # a spoken "change your face" reaches the page
    assert "contour: Face" in web_text("face.js")


@pytest.mark.parametrize("name", SCREEN_ASSETS)
async def test_black_screen_page_is_served(name):
    async with TestClient(TestServer(create_app(UIHub()))) as client:
        response = await client.get(f"/static/{name}")
        assert response.status == 200


def test_black_screen_page_loads_its_effect_and_never_connects():
    html = (WEB_DIR / "screen.html").read_text(encoding="utf-8")
    assert "/static/screen.js" in html and "/static/screen.css" in html
    js = (WEB_DIR / "screen.js").read_text(encoding="utf-8")
    assert "WebSocket" not in js  # it must not count as a face or get ARVEX's audio


def test_face_waits_for_the_other_screens():
    js = web_text("app.js")
    assert 'params.get("at")' in js and "held" in js
    assert "body.held" in web_text("style.css")


def test_side_screens_show_the_landscape_scene():
    html = (WEB_DIR / "screen.html").read_text(encoding="utf-8")
    assert "/static/face.js" in html and 'id="scene"' in html
    js = (WEB_DIR / "screen.js").read_text(encoding="utf-8")
    assert "scene: true" in js and "ARVEX screen" in js  # the title keeps it off the taskbar
    face = web_text("face.js")
    assert "this.scene" in face and "this.intro < 1 ? SCENE_INTRO_FPS : SCENE_IDLE_FPS" in face  # 30 fps, then idle
    assert "SCENE_INTRO_FPS = 31" in face
    assert "SCENE_DPR = 0.6" in face and "this.noBloom = this.scene" in face  # light on a laptop GPU


def test_face_and_side_screens_show_the_notes_sign():
    for page in ("index.html", "screen.html"):
        html = (WEB_DIR / page).read_text(encoding="utf-8")
        assert 'id="notes-sign"' in html and 'role="timer"' in html
        assert "/static/notes-sign.css" in html
        assert html.index("/static/notes-sign.js") < html.rindex("<script src")  # ready before app.js / screen.js
    app = web_text("app.js")
    assert 'case "notes":' in app and "notesSign.set(msg)" in app  # follows the notes message, not the state
    assert "msg.notes" in app  # the first message a new face gets
    assert "notesSign.set(health.notes)" in (WEB_DIR / "screen.js").read_text(encoding="utf-8")
    sign = (WEB_DIR / "notes-sign.js").read_text(encoding="utf-8")
    assert "Taking notes" in sign and "Notes paused" in sign
    css = (WEB_DIR / "notes-sign.css").read_text(encoding="utf-8")
    assert "prefers-reduced-motion" in css and "--notes-pulse" in css


def test_pages_have_the_arvex_icon():
    for page in ("index.html", "screen.html"):
        assert "/static/icon.svg" in (WEB_DIR / page).read_text(encoding="utf-8")


def test_side_screens_can_be_closed_without_a_taskbar_button():
    js = (WEB_DIR / "screen.js").read_text(encoding="utf-8")
    assert '"Escape"' in js and "window.close()" in js
    assert '"/health"' in js and "health.clients" in js  # closes with the face window, or when ARVEX stops


def test_particles_are_drawn_on_the_graphics_chip_with_a_2d_fallback():
    for page in ("index.html", "screen.html"):
        html = (WEB_DIR / page).read_text(encoding="utf-8")
        assert html.index("/static/particles-gl.js") < html.index("/static/face.js")  # ready before the face starts
        assert html.index("/static/particles-gl.js") < html.index(f"/static/{web_parts('face.js')[0].name}")
    gl = (WEB_DIR / "particles-gl.js").read_text(encoding="utf-8")
    assert "gl.blendFunc(gl.ONE, gl.ONE)" in gl  # adds up like the canvas's "lighter"
    assert "webglcontextlost" in gl and "return layer.gl ? layer : null" in gl
    face = web_text("face.js")
    assert "window.ArvexPoints.create()" in face and "gpu=0" in face
    # Laid over the canvas after the figure's black fill and before the bloom, so the order is unchanged.
    draw = face[face.index("    draw() {"):face.index("    /** The figure's outline")]
    assert draw.index("ctx.fill();") < draw.rindex("this.pts.drawOnto(ctx)") < draw.rindex("this.bloom();")


def test_a_slow_pc_gives_up_resolution_and_particles_before_the_bloom():
    face = web_text("face.js")
    steps = face[face.index("const QUALITY = ["):face.index("];", face.index("const QUALITY = ["))]
    rows = [line.strip() for line in steps.splitlines()[1:] if line.strip()]
    assert rows[0] == "{ scale: 1, lite: false, bloom: true },"
    assert rows[-1].endswith("bloom: false },") and all("bloom: true" in row for row in rows[:-1])
    assert "if (!this.scene) this.pace(" in face  # the side screens keep their own low frame rate


def test_frame_rate_counter_and_report():
    js = web_text("app.js")
    assert 'params.has("fps")' in js and 'type: "fps"' in js and 'e.key === "p"' in js
    assert ".fps-meter" in web_text("style.css")


def run_pace(frames):
    """Feed paceStep (web/face.js) one frame rate per second, in node, and return the quality steps."""
    import json
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    script = (
        "globalThis.window = globalThis; const args = process.argv.slice(1);"
        "args.slice(0, -1).forEach((part) => require(part));"  # face.js's parts, in page order (#1715)
        "const { paceStep } = window.ArvexFacePace; const p = {}; let q = 0; const out = [];"
        "JSON.parse(args[args.length - 1]).forEach((fps, s) => { q = paceStep(p, q, fps, s * 1000); out.push(q); });"
        "console.log(JSON.stringify(out));"
    )
    done = subprocess.run([node, "-e", script, *map(str, web_parts("face.js")), json.dumps(frames)],
                          capture_output=True, text=True, timeout=30, check=True)
    return json.loads(done.stdout)


def test_a_steady_30_fps_steps_the_quality_down_to_the_last_step():
    steps = run_pace([30] * 12)
    assert steps[:4] == [0, 1, 1, 2] and steps[-1] == 4  # two slow seconds per step, glow off last


def test_a_120_hz_screen_at_70_fps_counts_as_smooth():
    assert run_pace([70] * 20) == [0] * 20


def test_smooth_seconds_step_back_up_but_not_into_a_step_that_was_too_slow():
    steps = run_pace([40, 40] + [60] * 8 + [40, 40] + [60] * 30)
    assert steps[1] == 1 and steps[9] == 0  # down after two slow seconds, back up after eight smooth ones
    assert steps[11] == 1 and steps[-1] == 1  # slow again within 12 s: step 1 is now the best it tries


@pytest.mark.parametrize("name", [p.name for p in sorted(WEB_DIR.glob("*.js"))])
def test_face_scripts_parse(name):
    import shutil
    import subprocess

    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    done = subprocess.run([node, "--check", str(WEB_DIR / name)], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr


def test_a_face_hidden_for_the_sand_really_stops_drawing():
    # #670: "paused" set only on app.js's wrapper never reached the design, so the hidden face kept drawing.
    app = web_text("app.js")
    face = web_text("face.js")
    assert "set paused(on) { last.paused = !!on; shown.paused = !!on; }" in app
    assert "shown.paused = last.paused;" in app  # a design swapped in while hidden stays paused
    assert "if (this.paused) {" in face


def run_card(scenario):
    """Drive web/confirm-card.js in node with a fake DOM (tests/confirm_card_harness.js) and return what it did."""
    import json
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    harness = Path(__file__).with_name("confirm_card_harness.js")
    # encoding is set: Windows would decode the card's "✓" and "·" with its locale codec and fail.
    done = subprocess.run([node, str(harness), *map(str, web_parts("confirm-card.js")), scenario],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def test_a_confirm_message_opens_the_card_with_the_summary_word_for_word():
    out = run_card("confirm_opens")
    assert out["on"] and out["open"] and out["confirming"] == [True]
    assert out["summary"] == "Shut down the PC <b>now</b>"  # textContent, so markup is shown, not run
    assert out["yesHidden"] is False and out["hintHidden"] is True


def test_clicking_yes_or_no_sends_a_confirm_reply_with_the_card_id():
    out = run_card("yes_and_no_send_replies")
    assert out["sent"] == [{"type": "confirm_reply", "id": "c1", "approved": True},
                           {"type": "confirm_reply", "id": "c1", "approved": False}]


def test_a_strong_card_has_no_yes_and_nothing_can_send_approved_true():
    out = run_card("strong_has_no_yes")
    assert out["yesHidden"] is True and out["hintHidden"] is False and "yes, do it" in out["hint"]
    assert out["sent"] == [{"type": "confirm_reply", "id": "c1", "approved": False}]  # only the No click


def test_y_and_n_answer_a_card_and_other_keys_are_left_alone():
    out = run_card("keys")
    assert (out["y"], out["n"], out["x"]) == (True, True, False)
    assert [m["approved"] for m in out["sent"]] == [True, False]


def test_y_does_nothing_when_no_card_is_open():
    out = run_card("keys_with_no_card")
    assert out["used"] is False and out["sent"] == []


def test_a_confirm_without_an_id_or_summary_is_ignored():
    out = run_card("malformed_confirm_is_ignored")
    assert out == {"open": False, "on": False, "confirming": []}


def test_confirm_done_closes_the_card_even_for_another_id_and_names_the_outcome():
    out = run_card("done_closes_even_for_another_id")
    assert out["open"] is False and out["outcome"] == "timeout" and out["label"] == "No answer"
    assert out["confirming"] == [True, False]  # the amber look is released


def test_a_late_click_after_the_card_closed_sends_nothing():
    assert run_card("no_reply_after_done")["sent"] == []


def test_the_strip_shows_the_running_action_and_the_job_count():
    out = run_card("strip")
    assert out["during"] == ["Opening Chrome", " · 2 jobs running", True]
    assert out["done"] == "✓ Opening Chrome"
    assert out["one"] == " · 1 job running"
    assert out["none"] == ["", True]  # the finished action is held a moment before it fades
    assert out["bad"] == ""  # a nonsense count counts as none
    assert out["reset"] == ["", False]


def test_an_old_actions_finish_does_not_replace_a_newer_running_one():
    assert run_card("strip_ignores_stale_done")["text"] == "Second"


def test_a_dropped_link_closes_the_card():
    out = run_card("reset_closes")
    assert out["open"] is False and out["on"] is False and out["confirming"] == [True, False]


def test_the_face_page_wires_in_the_confirm_card_for_every_design():
    app = web_text("app.js")
    for case in ('case "confirm":', 'case "confirm_done":', 'case "action":', 'case "job":'):
        assert case in app
    assert "confirmCard.reset()" in app  # a dropped link must not leave a card that looks answerable
    for name in ("face.js", "face-lifelike.js", "face-hologram.js", "face-jarvis.js"):
        assert "setConfirming" in (WEB_DIR / name).read_text(encoding="utf-8")


@pytest.mark.parametrize("page, prefix", [("app.js", "/audio/"), ("phone/phone.js", "/api/audio/")])
def test_faces_fetch_only_their_own_clip_path(page, prefix):
    """CodeQL request-forgery #2 #3: a speak message can't point the fetch (or the phone's token) elsewhere."""
    js = web_text(page)
    found = re.search(r"/\^(\\/(?:api\\/)?audio\\/)\(\[\\w-\]\+\)\$/\.exec\(msg\.url\)", js)
    assert found, "the clip url must be checked against the fixed pattern"
    pattern = re.compile("^" + found.group(1).replace("\\/", "/") + r"([\w-]+)$")
    assert pattern.match(prefix + "AbC_12-x")
    for bad in ("//evil.example/x", prefix + "../api/x", "https://evil.example" + prefix + "x", prefix + "a/b", prefix):
        assert not pattern.match(bad), bad
    assert f"fetch(`{prefix}${{encodeURIComponent(clip[1])}}`" in js and "fetch(msg.url" not in js


@pytest.mark.parametrize("page", ["app.js", "phone/phone.js"])
def test_face_designs_are_found_by_name_never_by_index(page):
    """CodeQL unvalidated-dynamic-method-call #9 #10: ?face=constructor or a "toString" message can't break the face."""
    js = web_text(page)
    assert "DESIGN_CLASSES.find(([known]) => known === name)" in js
    assert 'typeof Design === "function"' in js
    assert "new DESIGNS[" not in js and "new Design(" in js

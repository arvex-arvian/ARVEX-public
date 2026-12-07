"""HQ's GALLERY tab (#2013): Dilshan's own photos hung in a walk-through room, read only in his browser.

tests/hq_gallery_harness.js runs the page code in node with a small fake page and made-up photo sizes.
"""

import functools
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HQ = ROOT / "dashboard" / "hq"
GALLERY = ("hq-gallery-base.js", "hq-gallery-room.js", "hq-gallery.css")


@functools.cache  # the harness output is the same for every test: run it once
def _out() -> dict:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    done = subprocess.run([node, str(Path(__file__).with_name("hq_gallery_harness.js")), str(HQ)],
                          capture_output=True, text=True, encoding="utf-8", timeout=60, check=True)
    return json.loads(done.stdout)


def test_gallery_is_a_tab_after_cards_with_its_own_deep_link():
    html = (HQ / "index.html").read_text(encoding="utf-8")
    assert re.search(r'data-t="cards">CARDS</button><button data-t="gallery">GALLERY</button>', html)
    assert _out()["tabs"] == ["gallery", "gallery", None]
    hq = (HQ / "hq.js").read_text(encoding="utf-8")
    assert 'if(tab==="gallery")galStart();else galStop();' in hq and "galInit();" in hq
    for name in GALLERY:
        assert f'"{name}"' in html, name


def test_only_jpg_png_and_webp_are_kept_in_name_order_up_to_24():
    out = _out()
    assert out["accept"] == {"keep": ["a.webp", "b 9.png", "b 10.jpg", "IMG_1.JPG"],
                             "skipped": 4, "over": 0, "total": 8}
    assert out["acceptMany"] == [24, 0, 6]
    assert out["names"] == ["holiday 01", "a.b", "untitled", "noext"]


def _along(slot: dict, wall: dict) -> float:
    return (slot["x"] - wall["cx"]) * wall["ax"] + (slot["z"] - wall["cz"]) * wall["az"]


@pytest.mark.parametrize("n", [0, 1, 6, 13, 24, 30])
def test_frames_are_evenly_spaced_on_the_walls_and_never_overlap(n):
    out = _out()
    slots = next(x["slots"] for x in out["layouts"] if x["n"] == n)
    walls, gal = out["walls"], out["gal"]
    assert len(slots) == min(n, 24)
    for k, wall in enumerate(walls):
        on = sorted(_along(s, wall) for s in slots if s["wall"] == k)
        mine = [s for s in slots if s["wall"] == k]
        for s in mine:
            assert abs(_along(s, wall)) + s["w"] / 2 <= wall["len"] / 2 - 0.2  # clear of the corners
            assert s["rotY"] == wall["rotY"] and s["y"] - s["h"] / 2 > 0.5 and s["y"] + s["h"] / 2 < gal["room"]["h"]
        gaps = [b - a for a, b in zip(on, on[1:], strict=False)]
        assert all(math.isclose(g, gaps[0]) for g in gaps)  # even spacing
        assert all(g - mine[0]["w"] >= gal["gap"] - 1e-9 for g in gaps)  # never closer than the gap
    if n:
        counts = [sum(s["wall"] == k for s in slots) for k in range(4)]
        assert max(counts) - min(counts) <= max(2, n // 4)  # shared out by wall length


def test_photos_keep_their_aspect_ratio_inside_the_frame_box():
    mat = _out()["gal"]["mat"]
    for w, h, fit in _out()["fits"]:
        assert fit["w"] * (1 + 2 * mat) <= 1.1 + 1e-9 and fit["h"] * (1 + 2 * mat) <= 1.1 + 1e-9
        if w and h:
            assert math.isclose(fit["w"] / fit["h"], w / h)
            assert math.isclose(max(fit["w"], fit["h"]) * (1 + 2 * mat), 1.1)


def test_walking_moves_and_turns_and_never_goes_through_a_wall():
    s, gal = _out()["steps"], _out()["gal"]
    walk = gal["walk"] * 0.1
    assert s["fwd1"]["z"] == pytest.approx(3.2 - walk) and s["fwd1"]["x"] == pytest.approx(0)
    assert s["back"]["z"] == pytest.approx(3.2 + walk) and s["strafe"]["x"] == pytest.approx(walk)
    assert s["turn1"]["yaw"] == pytest.approx(90) and s["left"]["yaw"] == pytest.approx(1)
    edge_x, edge_z = 6 - gal["wallMargin"], 4 - gal["wallMargin"]
    assert s["intoNorth"]["z"] == pytest.approx(-edge_z) and s["intoSouth"]["z"] == pytest.approx(edge_z)
    assert s["intoEast"]["x"] == pytest.approx(edge_x)
    assert (s["corner"]["x"], s["corner"]["z"]) == (pytest.approx(-edge_x), pytest.approx(-edge_z))
    # a long pause between frames (a busy PC) or a bad time never jumps, and input past full speed is full speed
    assert s["bigDt"] == s["fwd1"] and s["over"] == s["fwd1"] and s["nanDt"]["z"] == pytest.approx(3.2)
    assert s["sameObj"] is True  # the frame loop reuses one object


def test_speed_eases_in_and_out_unless_motion_is_reduced():
    assert _out()["ramp"] == [pytest.approx(0.5), 1, pytest.approx(0.5), 1, pytest.approx(-0.5)]


def test_keys_walk_and_choose_but_never_while_typing_or_with_a_shortcut():
    assert _out()["keys"] == ["fwd", "fwd", "back", "left", "right", "pick", None,
                              None, None, None, None, None, None, "fwd"]


def test_the_hud_says_what_was_hung_and_what_was_left_out():
    assert _out()["hud"] == ["GALLERY · NO PHOTOS YET", "GALLERY · NO JPG, PNG OR WEBP PHOTOS · 3 SKIPPED",
                             "GALLERY · HANGING 2 OF 5", "GALLERY · 4 PHOTOS · 1 CAN'T OPEN · 2 SKIPPED",
                             "GALLERY · 24 PHOTOS · 6 OVER THE 24 LIMIT", "GALLERY · 1 PHOTO"]


def test_photos_are_downscaled_in_the_browser_and_a_broken_one_is_null():
    d = _out()["decode"]
    assert d["big"] == [1600, 1200, [[1600, 1200]]] and d["tall"][:2] == [384, 1024] and d["small"][:2] == [800, 600]
    assert d["closed"] == 3  # every bitmap closed once drawn
    assert d["broken"] is None and d["brokenBlobs"] == {"made": 1, "revoked": 1}
    assert d["viaImg"][:2] == [1200, 800] and d["blobs"] == {"made": 2, "revoked": 2}  # the fallback revokes its URL


def test_the_empty_room_shows_ghost_frames_and_the_choose_buttons():
    out = _out()
    assert out["init"] == {"walls": 4, "ghosts": 8, "ghostPlaques": True, "hud": "GALLERY · NO PHOTOS YET",
                           "folder": True, "hint": "↑↓ / W S walk · ← → / A D turn · O choose photos", "state": "empty"}
    assert out["buttons"] == [1, 1]
    html = (HQ / "index.html").read_text(encoding="utf-8")
    assert '<input id="gal-files" type="file" multiple accept="image/jpeg,image/png,image/webp" hidden>' in html
    assert '<input id="gal-dir" type="file" multiple webkitdirectory hidden>' in html
    assert "They stay in this browser and are gone when you reload." in html


def test_picking_hangs_each_photo_with_its_plaque_and_marks_one_it_cannot_open():
    out = _out()
    assert out["loading"] == {"state": "loading", "frames": 4, "sheens": 4,
                              "hud": "GALLERY · HANGING 0 OF 4 · 1 SKIPPED", "inputEmptied": True}
    room = out["room"]
    assert room["state"] == "room" and room["hud"] == "GALLERY · 3 PHOTOS · 1 CAN'T OPEN · 1 SKIPPED"
    assert room["plaques"] == ["a", "b broken", "c", "d"]
    assert room["classes"] == ["gal-hang hung", "gal-hang bad", "gal-hang hung", "gal-hang hung"]
    assert room["photos"] == [[1000, 1500], None, [1600, 1067], [800, 800]]
    (aw, ah), _, (cw, ch), (dw, dh) = room["frameSizes"]
    assert ah > aw and cw > ch and dw == pytest.approx(dh)  # portrait, landscape and square frames


def test_choosing_again_replaces_the_room_and_drops_the_old_choice():
    out = _out()
    assert out["again"] == {"plaques": ["new"], "oldGone": True, "state": "room"}
    assert out["nothing"] == {"state": "empty", "hud": "GALLERY · NO JPG, PNG OR WEBP PHOTOS · 1 SKIPPED",
                              "ghosts": True}


def test_walking_by_keys_and_drag_runs_only_while_moving_and_only_on_the_tab():
    out = _out()
    assert out["keysWhileHidden"]["prevented"] is False and out["keysWhileHidden"]["raf"] == 0
    assert out["started"]["perspective"] == "914px" and out["started"]["cam"].startswith("translateZ(914px)")
    walk = out["walk"]
    assert walk["prevented"] is True and walk["moved"] > 0.8 and walk["looping"] == 1 and walk["stopsLooping"] == 0
    assert out["typing"] == {"prevented": False, "looping": 0}
    assert out["pickKey"] == 2  # O opens the picker (the button made the first)
    assert out["blurStops"] == 0
    assert out["drag"] == {"forward": True, "turned": True, "stops": 0}
    assert out["reduced"] == {"step": pytest.approx(15), "looping": 0}
    assert out["stopped"] == {"same": True, "looping": 0}
    assert out["reducedDrag"] == {"during": pytest.approx(0), "after": pytest.approx(15)}  # #2202: no smooth turn
    hide = out["pagehide"]  # #2202: a page restored from the back/forward cache shows the empty room
    assert hide["photos"] == 0 and hide["ghosts"] > 0 and hide["freed"] is True
    assert hide["state"] == "empty" and hide["hud"] == hide["emptyHud"]


def test_photos_never_leave_the_browser_and_nothing_is_kept():
    for name in GALLERY:
        text = (HQ / name).read_text(encoding="utf-8")
        for banned in ("fetch(", "XMLHttpRequest", "sendBeacon", "WebSocket", "localStorage", "sessionStorage",
                       "indexedDB", "caches.", "innerHTML", "console.log", "http://", "https://"):
            assert banned not in text, (name, banned)
    base = (HQ / "hq-gallery-base.js").read_text(encoding="utf-8")
    assert base.count("URL.createObjectURL(") == 1 and "URL.revokeObjectURL(url)" in base
    assert "createObjectURL" not in (HQ / "hq-gallery-room.js").read_text(encoding="utf-8")

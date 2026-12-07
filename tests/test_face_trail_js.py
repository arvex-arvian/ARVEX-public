"""The face's window trail (#1213): the direction maths and the timeline of web/trail.js, run in node."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parent.parent / "web"


@pytest.fixture(scope="module")
def result():
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    done = subprocess.run([node, str(Path(__file__).with_name("trail_harness.js")), str(WEB / "trail.js")],
                          capture_output=True, text=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(done.stdout)


def test_two_screen_layout_follows_the_monitors(result):
    # Face on the main screen: a window leaving it starts at the core and flies toward where it went.
    assert result["faceMain_toLeft"] == {"start": "core", "end": "left"}
    assert result["faceMain_leftToMain"] == {"start": "left", "end": "core"}
    assert result["faceMain_mainToRight"] == {"start": "core", "end": "right"}


def test_three_screen_layout_and_a_laptop_below(result):
    assert result["faceMain_toLaptopBelow"] == {"start": "core", "end": "down"}
    # The face on the left screen, a move between the others: both ends lie to the right of the face.
    assert result["faceLeft_mainToRight"] == {"start": "right", "end": "right"}


def test_unknown_face_screen_runs_the_way_the_window_moved(result):
    assert result["unknown_leftToMain"] == {"start": "left", "end": "right"}
    assert result["unknown_mainToLaptop"] == {"start": "up", "end": "down"}


def test_arc_bows_up_or_right_and_stays_inside_the_canvas(result):
    assert result["arcUp"] and result["arcRight"] and result["inset"]


def test_a_bad_message_gives_no_trail(result):
    assert result["bad"] == [None] * 5


def test_trail_ends_completely_and_a_replaced_one_fades_fast(result):
    assert result["midAdds"] and result["maxAlpha"]
    assert not result["doneEarly"] and result["doneLate"] and result["nothingAfter"]
    assert result["replacedGone"]


def test_reduced_motion_glow_rises_and_falls(result):
    assert result["calm"] == [0, 1, 0]


def test_the_page_loads_the_trail_before_the_face_and_uses_no_innerhtml():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    assert page.index("/static/trail.js") < page.index("/static/face.js")
    assert page.index("/static/trail.js") < page.index("/static/face-tokens.js")  # before every part too (#1715)
    assert "innerHTML" not in (WEB / "trail.js").read_text(encoding="utf-8")

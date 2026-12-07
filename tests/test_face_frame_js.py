"""The contour face's frame loop (#1405), run in node with a fake canvas and a fake clock (tests/face_harness.js).

FACE_BENCH=1 python -m pytest tests/test_face_frame_js.py -k bench -s prints the JavaScript time per frame
in each state, then where it goes (a CPU profile and the bytes allocated per frame). It never fails on a
number: timings depend on the machine.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from .web_files import web_parts

TESTS = Path(__file__).resolve().parent
WEB = TESTS.parent / "web"


def harness(mode: str, timeout: int = 60) -> object:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node isn't installed")
    done = subprocess.run([node, str(TESTS / "face_harness.js"), mode, str(WEB), *map(str, web_parts("face.js"))],
                          capture_output=True, text=True, encoding="utf-8", timeout=timeout, check=True)
    return json.loads(done.stdout)


@pytest.fixture(scope="module")
def result():
    return harness("check")


def test_state_changes_dont_jump_the_face_lines(result):
    # The waves' phase was time × a speed that changes with the state, so ten minutes in, each change
    # threw the lines 16-22 px in a frame. Now the phase runs on, only its speed eases: under 1 px a frame
    # at the quickest (thinking), so under 2 px leaves room without letting a jump through.
    assert 0 < result["steadyLineStep"] < 2
    assert max(result["stateChangeLineStep"]) < 2, result
    assert result["stateChangeSameLength"]  # every point was compared, none skipped


def test_state_changes_dont_jump_the_rings_dashes(result):
    # The rings' dashes ran 3× faster while thinking by multiplying the time, so going in or out of
    # thinking jumped them by thousands of pixels. A dash moves under 2 px a frame in any state.
    assert max(result["stateChangeRingStep"]) < 2, result


def test_state_changes_dont_jump_in_the_tv_layout(result):
    # The TV layout eases to its own brightness and ring values; the lines and dashes still only drift.
    assert max(result["tvStateChangeLineStep"]) < 2, result
    assert max(result["tvStateChangeRingStep"]) < 2, result
    assert result["tvStateChangeSameLength"]


def test_the_frame_loop_reuses_its_sparks(result):
    assert result["sprayReused"] and result["sprayMoving"] and result["sprayAlive"] and result["sprayPlume"]


def test_the_neck_and_chest_lines_are_built_once(result):
    # main rebuilt this list every frame, and its draw-call count matched too, so check it's the same list.
    assert result["bodyStrokesKept"]
    assert result["bodySameCalls"]


def test_side_screens_and_the_2d_fallback_still_draw_the_mountains(result):
    assert result["sceneParticles"] > 3000  # 5400 landscape particles on a side screen, most of them lit
    assert result["noGpuRects"] > 3000      # without WebGL, every lit particle is a fillRect


@pytest.mark.skipif(not os.environ.get("FACE_BENCH"), reason="set FACE_BENCH=1 to print the frame timings")
def test_bench_prints_frame_times():
    rows = harness("bench", timeout=600)
    print()
    print(f"{'state':<10} {'mean ms':>8} {'p99 ms':>8} {'max ms':>8} {'gc':>4} {'gc ms':>6}")
    for r in rows:
        print(f"{r['state']:<10} {r['meanMs']:>8} {r['p99Ms']:>8} {r['maxMs']:>8} {r['gc']:>4} {r['gcMs']:>6}")
    assert [r["state"] for r in rows] == ["idle", "listening", "thinking", "speaking"]
    for row in harness("profile", timeout=600):
        print(row)

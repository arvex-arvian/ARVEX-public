"""The room show plays ARVEX's own sand on its side screens (#1976), not the Tk overlay."""

import asyncio

from arvex.monitors import Monitor
from arvex.skills._sand_model import SandModel
from arvex.skills._sand_route import load_route
from arvex.skills._sand_web import web_sweep
from arvex.skills._show_screens import SandScreens

DILSHAN = [Monitor(1, 0, 0, 1920, 1200, primary=True), Monitor(2, 1907, -1707, 3440, 1440),
           Monitor(3, 1920, -267, 3440, 1440), Monitor(4, -13, -1080, 1920, 1080)]  # DLAP, TOP, BOT, ACER


def test_the_sweep_covers_only_this_pcs_screens_in_desktop_pixels_and_their_times():
    cfg = load_route()
    model = SandModel(cfg, "wake", cfg["shows"]["wake"]["face"], None)  # joined: the whole route, face on TOP
    local = {"BOT": (1920, -267, 3440, 1440), "TOP": (1907, -1707, 3440, 1440)}
    sweep = web_sweep(model, local, 1_000_000)
    mine = [s for s in model.segs if s["screen"] in local]
    assert sweep["from"] == 1_000_000 + round(mine[0]["t0"] * 1000)
    assert sweep["to"] == 1_000_000 + round(mine[-1]["t1"] * 1000)
    assert len(sweep["route"]) >= 2
    assert all(1907 <= x <= 1920 + 3440 and -1707 <= y <= -267 + 1440 for x, y in sweep["route"])


def test_no_sweep_when_none_of_the_route_is_on_this_pc():
    cfg = load_route()
    model = SandModel(cfg, "wake", cfg["shows"]["wake"]["face"], None)
    assert web_sweep(model, {"NOPE": (0, 0, 10, 10)}, 0) is None


def test_with_web_sand_the_show_hands_the_sweep_over_and_starts_no_overlay():
    got, spawned = [], []

    async def spawn(argv):
        spawned.append(argv)

    screens = SandScreens(host="dilshan", spawn=spawn, monitors=lambda: DILSHAN, windows=True,
                          clock=lambda: 1000.0, web=got.append)
    face_in = asyncio.run(screens.play("wake", 500, False))
    assert spawned == [] and len(got) == 1 and got[0]["from"] >= 1_000_500
    assert face_in > 0.5  # the face cue still comes, when the sand reaches TOP

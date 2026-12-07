"""The room show's route file and which of its screens a PC has (#1719 part C1). No real monitors."""

import json

import pytest

from arvex.config import PROJECT_ROOT
from arvex.monitors import Monitor
from arvex.skills._sand_route import ROUTE_FILE, face_for, load_route, local_screens, pick_host

DILSHAN = [Monitor(1, 1920, -267, 3440, 1440), Monitor(2, 1907, -1707, 3440, 1440),
           Monitor(3, -13, -1080, 1920, 1080), Monitor(4, 0, 0, 1920, 1200)]
PRIVATE = [Monitor(1, 0, 0, 1920, 1080), Monitor(2, -1080, -1480, 1080, 2560)]


def route():
    cfg = load_route()
    assert cfg is not None
    return cfg


def test_the_repo_route_is_the_approved_one_without_private_fields():
    proto = json.loads((PROJECT_ROOT / "prototypes" / "screen-runner" / "screens.json").read_text(encoding="utf-8"))
    cfg = json.loads(ROUTE_FILE.read_text(encoding="utf-8"))
    assert set(cfg) == {"screens", "shows"}  # no follower or WLED address, no running-man path
    assert cfg["screens"] == proto["screens"] and cfg["shows"] == proto["shows"]
    assert [s["screen"] for s in cfg["shows"]["wake"]["path"]] == ["LAP", "LEN", "BOT", "DLAP", "ACER", "TOP"]


@pytest.mark.parametrize("text", ["", "{not json", "[]", '{"screens": [], "shows": {}}'])
def test_a_broken_route_file_is_none(tmp_path, text):
    path = tmp_path / "screens.json"
    path.write_text(text, encoding="utf-8")
    assert load_route(path) is None


def test_a_missing_or_huge_route_file_is_none(tmp_path):
    assert load_route(tmp_path / "missing.json") is None
    path = tmp_path / "screens.json"
    path.write_bytes(b" " * 1_000_001)
    assert load_route(path) is None


@pytest.mark.parametrize("change", [
    lambda c: c["shows"]["wake"].update(face="NOPE"),
    lambda c: c["shows"]["wake"]["path"][0].update(screen="NOPE"),
    lambda c: c["shows"]["wake"]["path"][0].update(pts=[[0, "x"], [1, 1]]),
    lambda c: c["shows"]["wake"]["path"][0].update(dur=-1),
    lambda c: c["screens"][0].update(host="someone"),
    lambda c: c["shows"]["sleep"].pop("reverse_of"),
])
def test_a_route_with_a_bad_part_is_none(tmp_path, change):
    cfg = route()
    change(cfg)
    path = tmp_path / "screens.json"
    path.write_text(json.dumps(cfg), encoding="utf-8")
    assert load_route(path) is None


def test_the_host_is_the_one_whose_screens_match_the_monitors():
    cfg = route()
    assert pick_host(cfg, DILSHAN) == "dilshan"
    assert pick_host(cfg, PRIVATE) == "private"
    assert pick_host(cfg, [Monitor(1, 0, 0, 2560, 1440)]) is None  # nothing matches
    assert pick_host(cfg, [DILSHAN[3], Monitor(5, 0, 0, 1920, 1080)]) is None  # one each: a tie
    assert pick_host(cfg, []) is None


def test_local_screens_leave_out_the_other_host_and_missing_or_moved_monitors():
    cfg = route()
    assert local_screens(cfg, "dilshan", DILSHAN) == {"BOT": (1920, -267, 3440, 1440), "TOP": (1907, -1707, 3440, 1440),
                                                      "ACER": (-13, -1080, 1920, 1080), "DLAP": (0, 0, 1920, 1200)}
    assert local_screens(cfg, "private", DILSHAN) == {}  # never drawn on the wrong PC's layout
    moved = [Monitor(1, 1990, -267, 3440, 1440), DILSHAN[1]]  # BOT is 70 px off: not that screen any more
    assert local_screens(cfg, "dilshan", moved) == {"TOP": (1907, -1707, 3440, 1440)}
    near = [Monitor(1, 1950, -240, 3440, 1440)]  # within 40 px: still BOT
    assert list(local_screens(cfg, "dilshan", near)) == ["BOT"]


def test_the_face_is_on_top_when_this_pc_has_it_else_the_solo_face_else_none():
    cfg = route()
    assert face_for(cfg, local_screens(cfg, "dilshan", DILSHAN)) == "TOP"
    assert face_for(cfg, local_screens(cfg, "private", PRIVATE)) == "LAP"
    assert face_for(cfg, ["BOT", "ACER"]) is None  # TOP unplugged on DILSHAN: sand but no face

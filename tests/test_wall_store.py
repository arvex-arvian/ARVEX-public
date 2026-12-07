"""The wall touchscreen's saved calibration (#1946): round trip, and every bad file counts as "not set up".
Temporary files only."""

import json
import logging

import pytest

from arvex import wall_store

CORNERS = [(0.30, 0.20), (0.70, 0.20), (0.80, 0.70), (0.20, 0.70)]
SCREEN = (1920, 0, 3840, 1080)


def test_round_trip_holds_only_the_version_corners_and_screen(tmp_path):
    path = tmp_path / "data" / "wall_touch.json"
    assert wall_store.save(path, CORNERS, SCREEN)
    assert json.loads(path.read_text(encoding="utf-8")).keys() == {"v", "corners", "screen"}
    assert wall_store.load(path) == wall_store.Saved(tuple(CORNERS), SCREEN)
    assert not (tmp_path / "data" / "wall_touch.json.tmp").exists()


def test_missing_file_is_not_set_up(tmp_path):
    assert wall_store.load(tmp_path / "nope.json") is None


@pytest.mark.parametrize("text", [
    "{not json",
    "[]",
    json.dumps({"v": 2, "corners": [list(c) for c in CORNERS], "screen": list(SCREEN)}),
    json.dumps({"v": 1, "corners": [list(c) for c in CORNERS[:3]], "screen": list(SCREEN)}),
    json.dumps({"v": 1, "corners": [list(c) for c in CORNERS], "screen": [0, 0, 0, 1080]}),
    json.dumps({"v": 1, "corners": [list(c) for c in CORNERS], "screen": [0, 0, 1920.5, 1080]}),
    json.dumps({"v": 1, "corners": [["a", 0.2]] + [list(c) for c in CORNERS[1:]], "screen": list(SCREEN)}),
    json.dumps({"v": 1, "corners": [[0.1, 0.5], [0.2, 0.5], [0.3, 0.5], [0.4, 0.5]], "screen": list(SCREEN)}),
    json.dumps({"v": 1, "corners": [list(c) for c in reversed(CORNERS)], "screen": list(SCREEN)}),  # out of order
])
def test_a_bad_file_is_not_set_up_and_logs_no_points(tmp_path, caplog, text):
    path = tmp_path / "wall_touch.json"
    path.write_text(text, encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger=wall_store.__name__):
        assert wall_store.load(path) is None
    assert "wall_touch.json" in caplog.text and "0.2" not in caplog.text and "0.7" not in caplog.text


def test_a_failed_save_says_so_and_leaves_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "wall_touch.json"
    assert wall_store.save(path, CORNERS, SCREEN)

    def refuse(src, dst):
        raise PermissionError("locked")

    monkeypatch.setattr(wall_store.os, "replace", refuse)
    assert not wall_store.save(path, CORNERS, (0, 0, 1920, 1080))
    assert wall_store.load(path).screen == SCREEN


def test_screen_of_a_monitor_rect_and_of_air_controls_desktop_box():
    from types import SimpleNamespace

    from arvex.airgestures import Rect

    assert wall_store.screen_of(Rect(1920, 0, 3840, 1080)) == SCREEN
    assert wall_store.screen_of(SimpleNamespace(left=-1920, top=0, width=1920, height=1080)) == (-1920, 0, 0, 1080)

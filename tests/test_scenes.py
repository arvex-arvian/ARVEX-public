"""Light scenes from `config/scenes/` (#1702): the shipped ones load, phrases are normalised, and a broken or
unknown scene is skipped with a warning, never raised. Nothing here touches the network or the lights."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from arvex import scenes as S


def write(folder: Path, name: str, data: object) -> None:
    (folder / f"{name}.json").write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")


GOOD = {"name": "glow", "phrases": ["Glow, please!", "lights  to GLOW"], "loop": True, "max_seconds": 60,
        "steps": [{"zones": {"all": {"on": True, "bri": 40, "col": [[0, 200, 255]]}, "shelf": {"on": False}},
                   "hold": 2}]}


def test_the_three_shipped_scenes_load():
    found = S.load_scenes()
    assert set(found) == {"wake", "sleep", "party"}
    assert found["party"].loop is True and {"party mode", "dance"} <= set(found["party"].phrases)
    assert found["wake"].loop is False and found["sleep"].steps[-1].zones["all"] == {"on": False}
    assert all(s.desk is None for s in found.values())


def test_a_scene_is_normalised(tmp_path):
    write(tmp_path, "glow", GOOD)
    scene = S.load_scenes(tmp_path)["glow"]
    assert scene.phrases == ("glow please", "lights to glow")
    assert scene.steps[0].hold == 2.0 and scene.steps[0].zones["shelf"] == {"on": False}
    assert scene.max_seconds == 60.0


def test_the_file_name_is_the_name_when_none_is_given(tmp_path):
    write(tmp_path, "evening", {k: v for k, v in GOOD.items() if k != "name"})
    assert list(S.load_scenes(tmp_path)) == ["evening"]


def test_max_seconds_is_capped_at_thirty_minutes(tmp_path):
    write(tmp_path, "glow", dict(GOOD, max_seconds=99999))
    assert S.load_scenes(tmp_path)["glow"].max_seconds == S.CAP_SECONDS


def bad_state(**state) -> dict:
    return dict(GOOD, steps=[{"zones": {"all": state}, "hold": 1}])


@pytest.mark.parametrize("data", [
    "{ this is not json", "[1, 2]", dict(GOOD, name="Bad Name!"), dict(GOOD, phrases="glow"),
    dict(GOOD, loop="yes"), dict(GOOD, max_seconds=0), dict(GOOD, max_seconds=True), dict(GOOD, steps=[]),
    {k: v for k, v in GOOD.items() if k != "steps"}, dict(GOOD, steps=["red"]),
    dict(GOOD, steps=[{"zones": {}, "hold": 1}]), dict(GOOD, steps=[{"zones": {"Desk Lamp": {"on": True}}}]),
    dict(GOOD, steps=[{"zones": {"all": {"on": True}}, "hold": 0.01}]),
    dict(GOOD, steps=[{"zones": {"all": {"on": True}}, "hold": "1"}]),
    bad_state(), bad_state(on="yes"), bad_state(bri=256), bad_state(bri=-1), bad_state(fx=True),
    bad_state(col=[[255, 0]]), bad_state(col=[[0, 0, 0]] * 4), bad_state(col="red"), bad_state(ps=1),
    bad_state(on=True, url="http://example.com"),
])
def test_broken_and_unknown_scenes_are_skipped_not_raised(tmp_path, caplog, data):
    write(tmp_path, "aaa-good", dict(GOOD, name="good"))
    write(tmp_path, "bad", data)
    assert list(S.load_scenes(tmp_path)) == ["good"]
    assert "skipped" in caplog.text


def test_a_repeated_name_keeps_the_first(tmp_path, caplog):
    write(tmp_path, "a", GOOD)
    write(tmp_path, "b", dict(GOOD, phrases=["other"]))
    found = S.load_scenes(tmp_path)
    assert found["glow"].phrases == ("glow please", "lights to glow")
    assert "already used" in caplog.text


def test_a_missing_folder_gives_no_scenes(tmp_path):
    assert S.load_scenes(tmp_path / "nope") == {}


def test_only_so_many_files_are_read(tmp_path):
    for i in range(S.MAX_SCENES + 5):
        write(tmp_path, f"s{i:03}", dict(GOOD, name=f"s{i:03}"))
    assert len(S.load_scenes(tmp_path)) == S.MAX_SCENES


def test_a_desk_move_is_kept_as_data_for_later():
    """The desk control (#1664) will read it; this ticket only carries it."""
    assert S.parse_scene(dict(GOOD, desk="bounce")).desk == "bounce"


def test_a_checked_state_is_a_copy():
    col = [[1, 2, 3]]
    state = S.check_state({"col": col}, "x")
    col[0][0] = 9
    assert state == {"col": [[1, 2, 3]]}

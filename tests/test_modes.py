"""Mode files (#1944): `config/modes/game.json` is valid and holds the phrases, the kept screen and the preset, and a
broken file is logged and turns the mode off. Pure code: no screens, no desk."""

import json
import logging

import pytest

from arvex.modes import MODES_DIR, load_mode, parse_mode

GOOD = {"name": "game", "on": ["game mode"], "off": ["game mode off"], "keep_screens": ["BOT"], "desk_on": "m2",
        "desk_off": None, "say_on": "Game mode on.", "say_off": "Game mode off.",
        "say_already_off": "Game mode is already off."}


def test_the_repo_game_mode_file_has_every_phrase_the_screen_to_keep_and_m2():
    mode = load_mode(MODES_DIR / "game.json")
    assert mode is not None
    for text in ("game mode", "Game mode on", "PS5 mode", "ps 5 mode", "PS5 mode!"):
        assert mode.match(text) == "on", text
    for text in ("game mode off", "PS5 mode off", "end game mode"):
        assert mode.match(text) == "off", text
    for text in ("what is game mode", "game", "mode", "game mode please now"):
        assert mode.match(text) is None, text
    assert mode.keep_screens == {"BOT"} and mode.desk_on == "m2" and mode.desk_off is None
    assert (mode.say_on, mode.say_off, mode.say_already_off) == (
        "Game mode on.", "Game mode off.", "Game mode is already off.")


@pytest.mark.parametrize("change", [
    {"desk_on": "save"}, {"desk_on": "up"}, {"desk_on": "down"}, {"desk_off": "m5"}, {"desk_on": 2},
    {"on": []}, {"on": "game mode"}, {"off": ["game mode"]}, {"on": ["!!"]}, {"name": "Game Mode"},
    {"keep_screens": "BOT"}, {"keep_screens": ["B O T"]}, {"say_on": ""}, {"say_off": None},
    {"both_pcs": "yes"}, {"both_pcs": 1},
])
def test_a_file_that_names_save_up_down_or_is_broken_is_refused(change):
    with pytest.raises(ValueError):
        parse_mode({**GOOD, **change})


def test_load_mode_logs_and_turns_off_for_a_missing_broken_or_huge_file(tmp_path, caplog):
    caplog.set_level(logging.INFO, "arvex.modes")
    assert load_mode(tmp_path / "none.json") is None
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert load_mode(bad) is None
    save = tmp_path / "save.json"
    save.write_text(json.dumps({**GOOD, "desk_on": "save"}), encoding="utf-8")
    assert load_mode(save) is None
    huge = tmp_path / "huge.json"
    huge.write_text(" " * 30_000, encoding="utf-8")
    assert load_mode(huge) is None
    assert "No mode file none.json" in caplog.text and "save.json skipped" in caplog.text
    assert "too big" in caplog.text


def test_a_good_file_loads(tmp_path):
    path = tmp_path / "game.json"
    path.write_text(json.dumps(GOOD), encoding="utf-8")
    assert load_mode(path) == parse_mode(GOOD)


def test_both_pcs_is_off_unless_the_file_says_so_and_on_for_game_mode():
    assert parse_mode(GOOD).both_pcs is False and parse_mode({**GOOD, "both_pcs": True}).both_pcs is True
    assert load_mode(MODES_DIR / "game.json").both_pcs is True

"""Ending game mode (#1922): "normal screens" as well as "game mode off", and the stop file `data/game.stop`, watched
only while game mode is on. Fake screens, monitors and desk; the stop file lives in a temp folder."""

import asyncio

import pytest

from arvex.screens import screens_command
from arvex.skills import SkillContext, find_skill, load_skills
from arvex.skills._mode_stopfile import POLL_SECONDS, STOP_FILE, StopFile

from .game_mode_fakes import FakeBlack, build, say, settle, temp_stop

ON, OFF, ALREADY_OFF = "Game mode on.", "Game mode off.", "Game mode is already off."
NORMAL = ["normal screens", "normal screens please", "back to normal screens", "ARVEX, normal screens",
          "go back to normal screens"]
SCREENS = ["all screens", "use all screens", "single screen", "close all screens", "close the other screens"]


@pytest.mark.parametrize("text", NORMAL)
def test_normal_screens_reaches_game_mode_as_off(text):
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and found[0].name == "game_mode" and found[1] == "off"


@pytest.mark.parametrize("text", NORMAL)
def test_normal_screens_is_not_a_screens_command(text):
    assert screens_command(text) is None


@pytest.mark.parametrize("text", SCREENS)
def test_the_screens_phrases_never_start_or_end_game_mode(text):
    assert screens_command(text) is not None  # still the screens command
    found = find_skill(load_skills(SkillContext()), text)
    assert found is None or found[0].name != "game_mode"


@pytest.mark.parametrize("text", NORMAL)
async def test_normal_screens_ends_game_mode_like_game_mode_off(text):
    g = build()
    assert await say(g, "game mode") == ON
    assert await say(g, text) == OFF
    assert g.black.hides == 1 and not g.game.active() and not g.game.stop_file.armed()


async def test_normal_screens_when_already_off_changes_nothing():
    g = build()
    assert await say(g, "normal screens") == ALREADY_OFF
    assert g.black.shows == [] and g.black.hides == 0 and g.bridge.presses == []


async def test_the_stop_file_ends_game_mode_within_two_seconds_and_is_deleted():
    stop = temp_stop(every=POLL_SECONDS)  # the real pace
    g = build(stop=stop)
    assert await say(g, "game mode") == ON
    stop.path.write_text("", encoding="utf-8")
    await settle(lambda: not g.game.active() and g.black.hides == 1 and not stop.path.exists(), timeout=2.0)
    assert not stop.armed()
    assert await say(g, "game mode off") == ALREADY_OFF


async def test_an_old_stop_file_is_deleted_at_start_and_doesnt_end_game_mode():
    stop = temp_stop()
    stop.path.write_text("", encoding="utf-8")
    g = build(stop=stop)
    assert await say(g, "game mode") == ON
    assert not stop.path.exists()  # gone before ARVEX answers
    await asyncio.sleep(0.05)  # several looks at 10 ms
    assert g.game.active() and g.black.hides == 0 and stop.armed()


async def test_nothing_is_watched_while_game_mode_is_off():
    stop = temp_stop()
    g = build(stop=stop)
    assert not stop.armed()
    await say(g, "game mode")
    assert stop.armed()
    await say(g, "game mode off")
    assert not stop.armed()
    stop.path.write_text("", encoding="utf-8")
    await asyncio.sleep(0.05)
    assert stop.path.exists() and g.black.hides == 1  # nobody looked: it stays until the next game mode deletes it


async def test_game_mode_again_keeps_one_watch_and_closing_arvex_ends_it():
    stop = temp_stop()
    g = build(stop=stop)
    await say(g, "game mode")
    first = stop._task
    await say(g, "game mode")
    assert stop._task is first and stop.armed()
    await g.game.close()
    await asyncio.sleep(0)
    assert not stop.armed() and first.cancelled()


async def test_a_failed_show_while_on_ends_the_watch_too():
    g = build()
    await say(g, "game mode")
    g.black.n = 0
    await say(g, "game mode")
    assert not g.game.active() and not g.game.stop_file.armed()


async def test_a_failed_first_show_never_starts_the_watch():
    g = build(black=FakeBlack(n=0))
    await say(g, "game mode")
    assert not g.game.stop_file.armed()


class StuckFile(StopFile):
    """An old stop file that can't be deleted (locked, read-only)."""

    def _remove(self):
        return False

    def _exists(self):
        return True


async def test_an_old_stop_file_that_cant_be_deleted_never_ends_game_mode():
    stop = StuckFile(temp_stop().path, every=0.01)
    g = build(stop=stop)
    assert await say(g, "game mode") == ON
    await asyncio.sleep(0.05)
    assert not stop.armed() and g.game.active() and g.black.hides == 0
    assert await say(g, "normal screens") == OFF  # voice still ends it


async def test_the_file_is_deleted_even_when_ending_fails(tmp_path):
    stop = StopFile(tmp_path / "game.stop", every=0.01)

    async def boom():
        raise RuntimeError("helper gone")

    await stop.arm(boom)
    (tmp_path / "game.stop").write_text("", encoding="utf-8")
    await settle(lambda: not stop.armed())
    assert not (tmp_path / "game.stop").exists()


def test_the_stop_file_is_in_the_data_folder():
    assert STOP_FILE.name == "game.stop" and STOP_FILE.parent.name == "data"

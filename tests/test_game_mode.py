"""Offline "game mode" (#1944): on and off, the screens and the desk starting together, game mode twice, off when
already off, a restart, the phrases and who may ask. Fake screens, monitors and desk bridge."""

import asyncio
import time
from types import SimpleNamespace

import pytest

from arvex.skills import SkillContext, find_skill, load_skills
from arvex.skills.game_mode import AT_THE_PC, CANT_MATCH, SCREENS_FAILED, GameModeSkill

from .game_mode_fakes import FakeBlack, build, say, settle
from .test_sand_route import PRIVATE
from .test_skill_desk import FakeBridge

ON, OFF, ALREADY_OFF = "Game mode on.", "Game mode off.", "Game mode is already off."
DILSHAN_BLACK = sorted([(1907, -1707, 3440, 1440), (-13, -1080, 1920, 1080), (0, 0, 1920, 1200)])  # TOP ACER DLAP
WAKE_THEN_M2 = [("m2", 500), ("m2", 500)]


async def test_game_mode_blacks_out_all_but_bot_and_taps_m2_twice_one_second_apart():
    g = build()
    assert await say(g, "ARVEX, game mode") == ON
    assert g.black.shows == [DILSHAN_BLACK]
    await settle(lambda: g.bridge.presses == [("m2", 500)] and g.gap.asked)
    assert g.gap.asked == [1.0]
    g.gap.open()
    await settle(lambda: g.bridge.presses == WAKE_THEN_M2)
    assert g.bridge.stops == 0


async def test_private_blacks_out_lap_and_len():
    g = build(monitors=PRIVATE)
    assert await say(g, "PS5 mode") == ON
    assert g.black.shows == [sorted([(0, 0, 1920, 1080), (-1080, -1480, 1080, 2560)])]


async def test_the_desk_never_waits_for_the_screens():
    g = build(black=FakeBlack(hang=True))
    turn = asyncio.create_task(say(g, "game mode"))
    await settle(lambda: g.bridge.presses == [("m2", 500)])  # the first tap went while the screens still wait
    assert not turn.done()
    g.black.release.set()
    assert await turn == ON


class HangingBridge(FakeBridge):
    async def press(self, button, ms):
        self.presses.append((button, ms))
        await asyncio.sleep(3600)


async def test_the_screens_never_wait_for_the_desk_and_answer_well_inside_a_second():
    g = build(bridge=HangingBridge())
    started = time.perf_counter()
    assert await say(g, "game mode") == ON
    assert time.perf_counter() - started < 1.0 and g.black.shows == [DILSHAN_BLACK]
    await g.game.close()


async def test_game_mode_twice_shows_the_same_screens_again_and_adds_no_taps():
    g = build()
    await say(g, "game mode")
    g.gap.open()
    await settle(lambda: len(g.bridge.presses) == 2)
    assert await say(g, "game mode") == ON
    await asyncio.sleep(0.02)
    assert g.black.shows == [DILSHAN_BLACK, DILSHAN_BLACK]  # the helper reuses its windows (test_black_child)
    assert g.bridge.presses == WAKE_THEN_M2 and g.game.active()


async def test_after_esc_twice_game_mode_puts_the_screens_back_without_a_tap():
    g = build()
    g.gap.open()
    await say(g, "game mode")
    await settle(lambda: len(g.bridge.presses) == 2)
    g.black.up = False  # Esc twice on the black windows: ARVEX isn't told until it next asks
    assert await say(g, "game mode") == ON
    assert g.black.up and len(g.black.shows) == 2 and g.bridge.presses == WAKE_THEN_M2


async def test_off_brings_the_screens_back_and_leaves_the_desk_alone():
    g = build()
    await say(g, "game mode")
    g.gap.open()
    await settle(lambda: len(g.bridge.presses) == 2)
    assert await say(g, "game mode off") == OFF
    assert g.black.hides == 1 and not g.game.active()
    assert g.bridge.presses == WAKE_THEN_M2 and g.bridge.stops == 0


async def test_off_when_already_off_does_nothing():
    g = build()
    assert await say(g, "PS5 mode off") == ALREADY_OFF
    assert g.black.hides == 0 and g.bridge.presses == []


async def test_on_off_on_three_times_in_a_row():
    g = build()
    g.gap.open()
    for _ in range(3):
        assert await say(g, "game mode") == ON
        assert await say(g, "game mode off") == OFF
    assert len(g.black.shows) == 3 and g.black.hides == 3


async def test_closing_arvex_closes_the_helper_and_a_restart_starts_off():
    g = build()
    await say(g, "game mode")
    await g.game.close()
    assert g.black.closed and not g.game.active()
    again = build()  # a new ARVEX: nothing kept on disk
    assert await say(again, "game mode off") == ALREADY_OFF


async def test_no_desk_url_sends_nothing_and_the_screens_still_go_black():
    g = build(url=False)
    assert await say(g, "game mode") == ON
    await asyncio.sleep(0.02)
    assert g.bridge.presses == [] and g.black.shows == [DILSHAN_BLACK]


async def test_an_unknown_layout_blacks_out_nothing_and_says_so():
    g = build(monitors=[SimpleNamespace(x=0, y=0, width=2560, height=1440)])
    assert await say(g, "game mode") == CANT_MATCH
    assert g.black.shows == [] and not g.game.active()
    assert await say(g, "game mode") == CANT_MATCH  # never "Game mode on." with nothing black
    assert await say(g, "game mode off") == ALREADY_OFF


async def test_a_helper_that_shows_nothing_says_so_and_game_mode_stays_off():
    g = build(black=FakeBlack(n=0))
    assert await say(g, "game mode") == SCREENS_FAILED
    assert not g.game.active()
    await settle(lambda: g.black.warms == 2)  # a new helper starts now, not on the next command


async def test_game_mode_again_after_a_failed_show_tries_the_screens_again():
    g = build(black=FakeBlack(n=0))
    assert await say(g, "game mode") == SCREENS_FAILED
    g.black.n = None
    assert await say(g, "game mode") == ON
    assert g.black.shows == [DILSHAN_BLACK, DILSHAN_BLACK] and g.game.active()


async def test_a_failed_show_while_on_turns_game_mode_off_and_takes_the_rest_down():
    g = build()
    assert await say(g, "game mode") == ON
    g.black.n = 0
    assert await say(g, "game mode") == SCREENS_FAILED
    assert not g.game.active() and g.black.hides == 1


async def test_a_phone_ask_never_starts_game_mode():
    g = build()
    g.ctx.speaker = SimpleNamespace(trigger="remote", verdict="match")
    assert await say(g, "game mode") == AT_THE_PC
    assert g.black.shows == [] and g.bridge.presses == []


@pytest.mark.parametrize("text, want", [("game mode", "on"), ("ARVEX, PS5 mode", "on"), ("game mode on", "on"),
                                        ("game mode off", "off"), ("end game mode", "off")])
def test_the_phrases_reach_game_mode_before_any_other_skill(text, want):
    found = find_skill(load_skills(SkillContext()), text)
    assert found is not None and found[0].name == "game_mode" and found[1] == want


@pytest.mark.parametrize("text", ["what is game mode", "play a game", "party mode", "turn on dark mode",
                                  "is game mode on the ps5 any good"])
def test_other_sentences_are_not_game_mode(text):
    found = find_skill(load_skills(SkillContext()), text)
    assert found is None or found[0].name != "game_mode"


def test_a_missing_mode_file_turns_the_skill_off(tmp_path):
    assert GameModeSkill(mode_file=tmp_path / "none.json", screens=FakeBlack()).setup(SkillContext()) is False


async def test_set_up_warms_the_helper():
    g = build()
    await settle(lambda: g.black.warms == 1)

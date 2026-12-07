"""Game mode through the real assistant (#1944): typed or said, it is answered locally with no Claude call, says one
short line, and "stop" or "ARVEX, stop" in the 1 s gap sends no second desk tap. Fakes only."""

from arvex.assistant import Assistant
from arvex.skills import SkillContext
from arvex.skills._mode_desk import ModeDesk
from arvex.skills.desk import STOPPED, DeskSkill
from arvex.skills.game_mode import GameModeSkill

from .fakes import FakeSynth, RecordingHub
from .game_mode_fakes import FakeBlack, Gap, temp_stop
from .test_assistant import running, wait_for  # noqa: F401  (running is a fixture)
from .test_desk_stop import GatedBrain, ask, said
from .test_sand_route import DILSHAN
from .test_skill_desk import FakeBridge

ONE_TAP = [("m2", 500)]


def start(running):  # noqa: F811
    hub, brain, bridge, gap = RecordingHub(), GatedBrain(), FakeBridge(), Gap()
    ctx = SkillContext(hub=hub)
    desk = DeskSkill(bridge)
    game = GameModeSkill(screens=FakeBlack(), monitors=lambda: DILSHAN, desk=ModeDesk(ctx, sleep=gap),
                         stop_file=temp_stop())
    desk.setup(ctx)
    game.setup(ctx)
    assistant = running(Assistant(hub, brain, FakeSynth(), follow_up_seconds=0, skills=[game, desk],
                                  skill_context=ctx))
    ctx.assistant = assistant
    return hub, brain, bridge, gap, game, assistant


async def test_typed_game_mode_is_answered_locally_with_one_line(running):  # noqa: F811
    hub, brain, bridge, gap, game, assistant = start(running)
    await ask(hub, assistant, "game mode", 1)
    assert said(hub) == ["Game mode on."] and brain.prompts == []
    await wait_for(lambda: bridge.presses == ONE_TAP)
    gap.open()
    await wait_for(lambda: bridge.presses == ONE_TAP * 2)
    await ask(hub, assistant, "game mode off", 2)
    assert said(hub) == ["Game mode on.", "Game mode off."] and brain.prompts == []


async def test_stop_in_the_gap_goes_ahead_of_everything_and_sends_no_second_tap(running):  # noqa: F811
    hub, brain, bridge, gap, game, assistant = start(running)
    await ask(hub, assistant, "game mode", 1)
    await wait_for(lambda: bridge.presses == ONE_TAP)
    await ask(hub, assistant, "stop", 2)
    gap.open()
    await wait_for(lambda: bridge.stops >= 1)
    assert said(hub)[-1] == STOPPED and bridge.presses == ONE_TAP and brain.prompts == []
    assert game.screens.hides == 0  # a stop never brings the side screens back mid-game


async def test_arvex_stop_the_kill_switch_in_the_gap_sends_no_second_tap(running):  # noqa: F811
    hub, brain, bridge, gap, game, assistant = start(running)
    await ask(hub, assistant, "game mode", 1)
    await wait_for(lambda: bridge.presses == ONE_TAP)
    await ask(hub, assistant, "emergency stop", 2)
    gap.open()
    await wait_for(lambda: bridge.stops >= 1 and assistant.pause.paused)
    assert bridge.presses == ONE_TAP

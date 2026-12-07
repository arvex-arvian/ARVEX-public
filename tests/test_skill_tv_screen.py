"""Alerts on the TV by voice (#84): which screen is the TV, on/off, private, the last alert and "OK"."""

from types import SimpleNamespace

import pytest

from arvex import commands
from arvex.notify.channels import FaceChannel
from arvex.skills import SkillContext, discover
from arvex.skills.alerts import CANCELLED, NONE_ACTIVE, AlertsSkill
from arvex.skills.tv_screen import (
    SAID_ALREADY_OFF,
    SAID_ALREADY_ON,
    SAID_NO_ALERT,
    SAID_NO_BOARD,
    SAID_NO_TV,
    SAID_OFF,
    SAID_ON,
    SAID_PRIVATE,
    SAID_TEXT,
    TvScreenSkill,
)

from .test_tvboard import Rig


class FakeNotifier:
    def __init__(self, board):
        self.channels = {"face": FaceChannel(board)}
        self.urgent = False

    def cancel_urgent(self, reason="voice"):
        was, self.urgent = self.urgent, False
        return was


def make(**rig_kw):
    rig = Rig(**rig_kw)
    notifier = FakeNotifier(rig.board)
    ctx = SkillContext(notifier=notifier)
    skill = TvScreenSkill()
    assert skill.setup(ctx)
    return skill, ctx, rig


def test_discovered():
    assert TvScreenSkill in discover()


@pytest.mark.parametrize("text, wanted", [
    ("ARVEX, which screen is the TV?", "which"), ("what screen is the telly", "which"),
    ("Show alerts on the TV.", "on"), ("put the alerts on the TV", "on"),
    ("stop showing alerts on the TV", "off"), ("hide alerts on the television", "off"),
    ("keep the TV private", "private"), ("make the TV private please", "private"),
    ("show alert text on the TV", "text"), ("show the alert text on the TV", "text"),
    ("What was that alert?", "last"), ("read me the last alert", "last"),
])
def test_matches(text, wanted):
    assert TvScreenSkill().match(text) == wanted


@pytest.mark.parametrize("text", ["what's on TV", "show me the alerts", "turn on the TV", "which screen are you on",
                                  "is the TV private", "what alerts do I have", "ok", "dismiss"])
def test_does_not_match(text):
    assert TvScreenSkill().match(text) is None


@pytest.mark.parametrize("text", ["which screen is the TV", "show alerts on the TV", "stop showing alerts on the TV",
                                  "keep the TV private", "what was that alert", "ok", "dismiss"])
def test_not_taken_by_built_in_commands(text):
    for name in dir(commands):
        if name.endswith("_command") and name != "jobs_command":  # skills are asked before the jobs command
            assert not getattr(commands, name)(text), name


async def test_ok_is_ours_only_while_a_card_is_up():
    skill, ctx, rig = make(face=3)
    assert skill.match("OK") is None  # no card: "OK" goes to Claude
    await rig.board.alert("CI failed: red", urgent=False)
    for text in ("OK.", "okay", "dismiss", "dismiss the alert"):
        assert skill.match(text) == "dismiss"
    assert await skill.run(ctx, "dismiss") == ""  # silent: the card just goes
    assert len(rig.hub.of_type("alert_dismiss")) == 1
    assert skill.match("OK") is None
    await rig.board.alert("Build: done", urgent=False)
    rig.now += 20
    assert skill.match("OK") is None  # outside the 20 s window


async def test_which_screen_is_the_tv():
    skill, ctx, rig = make()
    assert await skill.run(ctx, "which") == "The TV is screen 3."
    rig.tv = None
    assert await skill.run(ctx, "which") == SAID_NO_TV


async def test_on_and_off():
    skill, ctx, rig = make(face=3)
    assert await skill.run(ctx, "on") == SAID_ALREADY_ON
    assert await skill.run(ctx, "off") == SAID_OFF
    assert not rig.board.on
    assert await skill.run(ctx, "off") == SAID_ALREADY_OFF
    assert not await rig.board.alert("CI failed: red", urgent=False)
    assert await skill.run(ctx, "on") == SAID_ON and rig.board.on


async def test_private_and_text_again():
    skill, ctx, rig = make(face=3)
    await rig.board.alert("CI failed: arvex main: tests red", urgent=True)
    assert await skill.run(ctx, "private") == SAID_PRIVATE and rig.board.private()
    assert rig.alerts()[-1]["private"] is True  # the card already up lost its text
    assert await skill.run(ctx, "text") == SAID_TEXT and not rig.board.private()
    assert rig.alerts()[-1]["title"] == "CI failed"


async def test_what_was_that_alert():
    skill, ctx, rig = make(face=3)
    assert await skill.run(ctx, "last") == SAID_NO_ALERT
    rig.board.private_forced = True  # the owner asked out loud, so it is read even when the TV is private
    await rig.board.alert("CI failed: arvex main: tests red", urgent=False)
    assert await skill.run(ctx, "last") == "At 9:04: CI failed. arvex main, tests red"


async def test_no_notifier():
    skill = TvScreenSkill()
    ctx = SkillContext()
    skill.setup(ctx)
    assert skill.match("OK") is None
    assert await skill.run(ctx, "which") == SAID_NO_TV
    assert await skill.run(ctx, "on") == SAID_NO_BOARD


# --- "I've seen it" (the alerts skill) ----------------------------------------------------------------------------
async def test_seen_takes_the_urgent_card_down_and_stops_the_repeats():
    rig = Rig(face=3)
    notifier = FakeNotifier(rig.board)
    rig.board.cancel_urgent = lambda: notifier.cancel_urgent("tv")
    notifier.urgent = True
    ctx = SkillContext(notifier=notifier)
    await rig.board.alert("CI failed: red", urgent=True)
    assert await AlertsSkill().run(ctx, "seen") == CANCELLED
    assert len(rig.hub.of_type("alert_dismiss")) == 1 and not notifier.urgent
    assert await AlertsSkill().run(ctx, "seen") == NONE_ACTIVE


async def test_seen_with_only_a_normal_card_leaves_it():
    rig = Rig(face=3)
    ctx = SkillContext(notifier=FakeNotifier(rig.board))
    await rig.board.alert("Build: done", urgent=False)
    assert await AlertsSkill().run(ctx, "seen") == NONE_ACTIVE
    assert rig.board.dismissable()


async def test_seen_without_a_board_works_as_before():
    notifier = SimpleNamespace(channels={}, cancel_urgent=lambda reason: True)
    assert await AlertsSkill().run(SkillContext(notifier=notifier), "seen") == CANCELLED

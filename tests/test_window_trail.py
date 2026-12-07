"""The window trail (#1213): the `window_moved` message from the windows skill and the "window trails" toggle."""

import pytest

from arvex.skills import SkillContext, discover
from arvex.skills.captions import CaptionSetting
from arvex.skills.window_trails import (
    SAID_ALREADY_OFF,
    SAID_ALREADY_ON,
    SAID_OFF,
    SAID_ON,
    WindowTrailsSkill,
    trails_command,
)
from arvex.winman import Rect

from .fakes import RecordingHub
from .test_skill_windows import FACE, S2, SCREENS, build, on, say


def with_hub(tmp_path, windows, screens=SCREENS):
    skill, ctx, wm, _ = build(tmp_path, windows, screens=screens)
    hub = RecordingHub()
    skill._ctx = SkillContext(hub=hub, assistant=ctx.assistant)
    return skill, ctx, wm, hub


def rect(m):
    return {"x": m.x, "y": m.y, "width": m.width, "height": m.height}


async def test_a_voice_move_sends_one_message_with_only_screen_rectangles(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, hub = with_hub(tmp_path, [FACE, chrome])
    assert await say(skill, ctx, "move Chrome to screen 1") == "Google Chrome's on screen 1."
    assert hub.of_type("window_moved") == [{"type": "window_moved", "old": rect(SCREENS[1]), "new": rect(SCREENS[0])}]
    assert len(hub.sent) == 1 and "Chrome" not in str(hub.sent)


async def test_a_throw_sends_the_same_message(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, hub = with_hub(tmp_path, [chrome])
    assert await say(skill, ctx, "throw this to the left") == "It's on screen 1."
    assert hub.of_type("window_moved") == [{"type": "window_moved", "old": rect(SCREENS[1]), "new": rect(SCREENS[0])}]


async def test_already_there_sends_nothing(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, hub = with_hub(tmp_path, [chrome])
    assert await say(skill, ctx, "move Chrome to screen 2") == "Google Chrome is already on screen 2."
    assert hub.sent == []


async def test_a_failed_move_sends_nothing(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, hub = with_hub(tmp_path, [chrome])
    wm.refuse = {5}
    await say(skill, ctx, "move Chrome to screen 1")
    assert hub.sent == []


async def test_one_screen_and_no_screen_that_way_send_nothing(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, hub = with_hub(tmp_path, [chrome], screens=SCREENS[1:2])
    await say(skill, ctx, "throw this to the left")
    await say(skill, ctx, "move Chrome to the next screen")
    assert hub.sent == []
    skill, ctx, wm, hub = with_hub(tmp_path / "b", [chrome])
    await say(skill, ctx, "throw this up")  # nothing above
    assert hub.sent == []


async def test_a_move_without_a_hub_still_works(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [chrome])
    assert await say(skill, ctx, "move Chrome to screen 1") == "Google Chrome's on screen 1."


async def test_a_broadcast_that_fails_does_not_undo_the_move(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, hub = with_hub(tmp_path, [chrome])

    async def boom(message):
        raise RuntimeError("socket gone")
    hub.broadcast = boom
    assert await say(skill, ctx, "move Chrome to screen 1") == "Google Chrome's on screen 1."


# ---- the toggle ----

@pytest.mark.parametrize("text", ["turn window trails off", "turn off window trails", "stop the window trails",
                                  "no window trails", "ARVEX, turn window trails off."])
def test_off_phrases(text):
    assert trails_command(text) is False


@pytest.mark.parametrize("text", ["turn window trails on", "turn on window trails", "show window trails"])
def test_on_phrases(text):
    assert trails_command(text) is True


@pytest.mark.parametrize("text", ["what are window trails?", "turn off the lights", "move Chrome to screen 2",
                                  "turn off captions", "window trails", ""])
def test_not_trail_commands(text):
    assert trails_command(text) is None


def test_found_and_not_taken_by_the_windows_skill(tmp_path):
    assert WindowTrailsSkill in discover()
    skill, *_ = build(tmp_path, [])
    assert skill.match("turn window trails off") is None


async def test_toggle_replies_saves_and_survives_a_restart(tmp_path):
    path = tmp_path / "window_trails.json"
    hub = RecordingHub()
    ctx = SkillContext(hub=hub)
    skill = WindowTrailsSkill(CaptionSetting(path))
    assert skill.setup(ctx)
    assert await skill.run(ctx, False) == SAID_OFF
    assert await skill.run(ctx, False) == SAID_ALREADY_OFF
    assert hub.of_type("window_trails") == [{"type": "window_trails", "on": False}] * 2
    again = WindowTrailsSkill(CaptionSetting(path))
    again.setup(SkillContext(hub=RecordingHub()))
    assert again.setting.on is False
    assert await again.run(ctx, True) == SAID_ON
    assert await again.run(ctx, True) == SAID_ALREADY_ON


async def test_default_is_on_and_the_face_is_told_when_it_connects_and_on_w(tmp_path):
    hub = RecordingHub()
    skill = WindowTrailsSkill(CaptionSetting(tmp_path / "t.json"))
    skill.setup(SkillContext(hub=hub))
    await hub.handle_message({"type": "face_shown", "face": "contour"})
    assert hub.of_type("window_trails") == [{"type": "window_trails", "on": True}]
    await hub.handle_message({"type": "window_trails", "on": False})
    await hub.handle_message({"type": "window_trails", "on": "yes"})  # not a boolean: ignored
    assert skill.setting.on is False

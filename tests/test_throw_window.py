"""Throwing a window to the screen in a direction (#1210), with a fake window manager. No Windows needed."""

import pytest

from arvex.actionlog import ActionLog
from arvex.skills.pc import CANT
from arvex.skills.windows import NOTHING_IN_FRONT
from arvex.winman import Rect

from .test_skill_windows import FACE, S2, SCREENS, build, on, say


@pytest.mark.parametrize("text,request_", [
    ("throw this to the left", ("throw", "left")), ("ARVEX, throw this left screen", ("throw", "left")),
    ("throw it right", ("throw", "right")), ("throw that window to the up screen", ("throw", "up")),
    ("send this down", ("throw", "down")), ("move this up", ("throw", "up")),
    ("send this to the left screen", ("throw", "left")), ("move this to the right monitor", ("throw", "right")),
    ("put it on the left display", ("throw", "left"))])
def test_throw_phrases(tmp_path, text, request_):
    skill, *_ = build(tmp_path, [])
    assert skill.match(text) == request_


@pytest.mark.parametrize("text,action", [  # a half snap or a numbered screen keeps its old meaning
    ("send this to the left", "left"), ("send this left", "left"), ("move this to the right", "right"),
    ("put it on the left", "left"), ("put Chrome on the left", "left"), ("send Chrome to the right", "right"),
    ("move Chrome to screen 2", "screen:2"), ("put this on the next screen", "screen:next")])
def test_snap_and_numbered_screens_are_not_throws(tmp_path, text, action):
    skill, *_ = build(tmp_path, [])
    got = skill.match(text)
    assert got is not None and got[0] == action


@pytest.mark.parametrize("text", ["throw Chrome left", "throw this away", "send Chrome down", "throw this to the moon"])
def test_throw_with_an_app_or_oddity_is_left_for_others(tmp_path, text):
    skill, *_ = build(tmp_path, [])
    got = skill.match(text)
    assert got is None or got[0] != "throw"


async def test_throw_left_moves_the_front_window_and_keeps_its_size(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [FACE, chrome])
    assert await say(skill, ctx, "throw this to the left") == "It's on screen 1."
    (what, handle, rect), = wm.calls
    assert (what, handle) == ("place", 5) and (rect.width, rect.height) == (1000, 700)
    assert rect.right <= 0  # on the left screen


async def test_throw_right_to_a_smaller_screen_shrinks_and_maximised_stays(tmp_path):
    wide = on(6, "VS Code", Rect(0, 0, 2560, 1400), S2, maximised=True)
    skill, ctx, wm, _ = build(tmp_path, [wide])
    assert await say(skill, ctx, "send this to the right screen") == "It's on screen 3."
    place, maximise = wm.calls
    assert place[2].width == 1080 and maximise == ("maximise", 6)


async def test_no_screen_that_way_and_one_screen_say_so_and_move_nothing(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [chrome])
    assert await say(skill, ctx, "throw this up") == "There's no screen that way."
    single, ctx1, wm1, _ = build(tmp_path / "b", [chrome], screens=SCREENS[1:2])
    assert await say(single, ctx1, "throw this left") == "I only see one screen."
    blind, ctx2, wm2, _ = build(tmp_path / "c", [chrome], screens=[])
    assert await say(blind, ctx2, "throw this left") == "I can't see your screens from here."
    assert wm.calls == wm1.calls == wm2.calls == []


async def test_throw_skips_arvex_own_windows_and_says_so_when_nothing_else_is_open(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [FACE, chrome])
    await say(skill, ctx, "throw this left")
    assert [c[1] for c in wm.calls] == [5]  # never the face (handle 1)
    only_face, ctx2, wm2, _ = build(tmp_path / "b", [FACE])
    assert await say(only_face, ctx2, "throw this left") == NOTHING_IN_FRONT and wm2.calls == []


async def test_a_minimised_front_window_is_not_thrown(tmp_path):
    hidden = on(8, "Spotify", Rect(-32000, -32000, -31840, -31973), S2, minimised=True)
    skill, ctx, wm, _ = build(tmp_path, [hidden])
    assert await say(skill, ctx, "throw this left") == NOTHING_IN_FRONT and wm.calls == []


async def test_a_window_windows_refuses_says_so(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [chrome], refuse={5})
    assert await say(skill, ctx, "throw this left") == "Windows didn't let me move that one."


async def test_throw_goes_through_the_same_gate_as_arrange_windows(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [chrome], paused=True)
    assert "paused" in await say(skill, ctx, "throw this left") and wm.calls == []
    assert "paused" in await skill.throw((-1, 0), ctx, quiet=True)
    skill, ctx, wm, _ = build(tmp_path / "b", [chrome], enabled={"open_app"})
    assert await say(skill, ctx, "throw this left") == "Arranging windows is switched off." and wm.calls == []
    assert await skill.throw((-1, 0), ctx, quiet=True) == "Arranging windows is switched off."
    assert wm.calls == []


async def test_the_gesture_path_is_quiet_when_the_flick_goes_nowhere(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [chrome])
    assert await skill.throw((0, -1), ctx, quiet=True) is None  # nothing above
    assert await skill.throw((0, 0), ctx, quiet=True) is None  # no direction at all
    assert wm.calls == []
    assert await skill.throw((-300, 20), ctx, quiet=True) == "It's on screen 1."  # a raw flick vector
    assert wm.calls[0][:2] == ("place", 5)
    single, ctx1, _, _ = build(tmp_path / "b", [chrome], screens=SCREENS[1:2])
    assert await single.throw((-1, 0), ctx1, quiet=True) is None


async def test_the_gesture_path_uses_the_context_kept_at_setup(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [chrome])
    assert await skill.throw((-1, 0)) == "I can't do that just now."  # no gate known: refuse, don't move
    skill._ctx = ctx  # what setup() keeps when ARVEX starts
    assert await skill.throw((-1, 0)) == "It's on screen 1."
    assert len(wm.calls) == 1


def _log_to(ctx, tmp_path):
    log = ActionLog(tmp_path / "actions.jsonl")
    ctx.assistant.brain.policy.actions = log
    return log


async def test_an_allowed_throw_leaves_an_audit_line_with_its_source(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [chrome])
    log = _log_to(ctx, tmp_path)
    assert await say(skill, ctx, "throw this left") == "It's on screen 1."
    assert await skill.throw((0, -1), ctx, quiet=True) is None  # a flick with nothing above
    voice, gesture = log.read()
    assert (voice["source"], voice["decision"], voice["ok"]) == ("voice", "allowed", True)
    assert voice["tool"] == "arrange_windows" and voice["inputs"] == {"action": "to_screen", "screen": "left"}
    assert (gesture["source"], gesture["ok"], gesture["inputs"]["screen"]) == ("gesture", False, "up")


@pytest.mark.parametrize("broken", ["windows", "place"])
async def test_a_failing_window_manager_is_caught_and_logged_not_raised(tmp_path, caplog, broken):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [chrome])
    log = _log_to(ctx, tmp_path)

    def boom(*_):
        raise RuntimeError("Google Chrome - secret tab")

    setattr(wm, broken, boom)
    assert await skill.throw((-1, 0), ctx, quiet=True) == CANT  # the gesture task never sees the exception
    assert await say(skill, ctx, "throw this left") == CANT
    assert wm.calls == []
    assert [e["ok"] for e in log.read()] == [False, False]
    assert all(e["result"] == "failed (RuntimeError)" for e in log.read())
    assert "RuntimeError" in caplog.text and "secret tab" not in caplog.text  # no window title in the log

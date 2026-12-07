"""Moving windows by screen nickname or place (#1212), with a fake window manager. No Windows needed."""

import pytest

from arvex.monitors import Monitor
from arvex.skills.windows import ArrangeWindowsTool
from arvex.tools import ToolContext
from arvex.winman import Rect

from .test_skill_windows import FACE, S1, S2, S3, SCREENS, build, on, say

# SCREENS: 1 left, 2 main (middle), 3 portrait right.
NAMES = "1:laptop,2:main,3:side-screen"
CHROME_AT_MAIN = (5, "Google Chrome", Rect(100, 200, 1100, 900), S2)


@pytest.mark.parametrize("text,request_", [
    ("move this to the laptop", ("screen:laptop", None)),
    ("ARVEX, send Chrome to the laptop screen", ("screen:laptop", "chrome")),
    ("take Spotify to main", ("screen:main", "spotify")),
    ("throw Spotify on the main monitor", ("screen:main", "spotify")),
    ("put this on the side screen", ("screen:side", None)),  # 3:side-screen, spoken "side screen"
    ("put Spotify onto side", ("screen:side", "spotify")),
    ("put Spotify on the left screen", ("screen:left", "spotify")),
    ("move VS Code to the top middle screen", ("screen:top middle", "vs code")),
    ("move this to the middle display", ("screen:middle", None)),
    ("move this to the bottom screen", ("screen:bottom", None)),
    ("move Chrome to screen 2", ("screen:2", "chrome")), ("move it to the next screen", ("screen:next", None)),
    ("move it to the other screen", ("screen:next", None)),
    ("move this to the left", ("left", None)), ("put Chrome on the left", ("left", "chrome"))])
def test_nickname_and_place_phrases(tmp_path, text, request_):
    skill, *_ = build(tmp_path, [], monitor_names=NAMES)
    assert skill.match(text) == request_


@pytest.mark.parametrize("text", [
    "move this to the kitchen", "move the meeting to main", "put it on the kitchen screen", "move this to the",
    "move Chrome to screen twelve", "move Chrome to the big screen"])
def test_unknown_names_are_not_claimed(tmp_path, text):
    skill, *_ = build(tmp_path, [], monitor_names=NAMES)
    assert skill.match(text) is None


def test_a_nickname_left_or_right_without_screen_stays_the_half_snap(tmp_path):
    skill, *_ = build(tmp_path, [], monitor_names="1:left,2:right")
    assert skill.match("move this to the left") == ("left", None)
    assert skill.match("put Chrome on the right") == ("right", "chrome")
    assert skill.match("send Chrome to the left screen") == ("screen:left", "chrome")  # with "screen": a screen


def test_without_nicknames_a_bare_name_is_not_claimed_but_places_work(tmp_path):
    skill, *_ = build(tmp_path, [])
    assert skill.match("move this to the laptop") is None
    assert skill.match("put Spotify on the left screen") == ("screen:left", "spotify")


async def test_this_to_a_nickname_moves_the_front_window(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [FACE, on(*CHROME_AT_MAIN)], monitor_names=NAMES)
    assert await say(skill, ctx, "move this to the laptop") == "It's on the laptop."
    (what, handle, rect), = wm.calls
    assert (what, handle) == ("place", 5) and (rect.width, rect.height) == (1000, 700)  # size kept
    assert S1.left <= rect.left and rect.right <= S1.right
    wm.calls.clear()
    assert await say(skill, ctx, "move Chrome to the side screen") == "Google Chrome's on the side-screen."
    assert S3.left <= wm.calls[0][2].left


async def test_already_there_names_the_nickname(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [on(*CHROME_AT_MAIN)], monitor_names=NAMES)
    assert await say(skill, ctx, "move this to main") == "It's already on the main."
    assert await say(skill, ctx, "move Chrome to the main screen") == "Google Chrome is already on the main."
    assert wm.calls == []


async def test_a_screen_with_no_nickname_reads_as_before(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [on(7, "Spotify", Rect(100, 100, 900, 800), S2)], monitor_names="1:laptop")
    assert await say(skill, ctx, "move Spotify to screen 3") == "Spotify's on screen 3."
    assert await say(skill, ctx, "move Spotify to the laptop") == "Spotify's on the laptop."


async def test_a_place_means_the_screen_in_that_spot(tmp_path):
    spot = on(7, "Spotify", Rect(2600, 100, 3500, 800), S3)
    skill, ctx, wm, _ = build(tmp_path, [FACE, spot], monitor_names=NAMES)
    assert await say(skill, ctx, "put Spotify on the left screen") == "Spotify's on the laptop."
    assert S1.left <= wm.calls[0][2].left
    wm.calls.clear()
    assert await say(skill, ctx, "move this to the middle screen") == "It's on the main."
    assert S2.left <= wm.calls[0][2].left and wm.calls[0][2].right <= S2.right


async def test_this_plus_left_screen_is_still_the_relative_throw(tmp_path):
    spot = on(7, "Spotify", Rect(2600, 100, 3500, 800), S3)  # on the right screen
    skill, ctx, wm, _ = build(tmp_path, [FACE, spot])
    assert skill.match("send this to the left screen") == ("throw", "left")
    assert await say(skill, ctx, "send this to the left screen") == "It's on screen 2."  # one over, not the far left
    assert S2.left <= wm.calls[0][2].left


async def test_a_name_that_fits_no_screen_moves_nothing_and_lists_the_screens(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [on(*CHROME_AT_MAIN)], monitor_names="1:laptop,2:main")
    assert skill.match("move Chrome to the side screen") is None  # not a configured nickname: left alone
    assert await say(skill, ctx, "move Chrome to the top screen") == "I see laptop, main and screen 3."
    assert wm.calls == []


async def test_a_nickname_for_an_unplugged_screen_moves_nothing(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [on(*CHROME_AT_MAIN)], screens=SCREENS[1:], monitor_names="1:laptop")
    assert await say(skill, ctx, "move Chrome to the laptop") == "I see screen 2 and screen 3."
    assert wm.calls == []


async def test_an_ambiguous_place_moves_nothing(tmp_path):
    stacked = [Monitor(1, 0, 0, 1920, 1080), Monitor(2, 0, 1080, 1920, 1080), Monitor(3, 1920, 0, 1920, 1080)]
    skill, ctx, wm, _ = build(tmp_path, [on(*CHROME_AT_MAIN)], screens=stacked, monitor_names="1:laptop")
    assert await say(skill, ctx, "move Chrome to the middle screen") == "I see laptop, screen 2 and screen 3."
    assert wm.calls == []


async def test_nicknames_follow_the_screens_read_on_each_move(tmp_path):
    layout = list(SCREENS[1:])
    skill, ctx, wm, _ = build(tmp_path, [on(*CHROME_AT_MAIN)], monitor_names="1:laptop")
    skill.desk.screens = lambda: list(layout)
    assert await say(skill, ctx, "move Chrome to the laptop") == "I see screen 2 and screen 3."
    layout.insert(0, SCREENS[0])  # the laptop is plugged in later
    assert await say(skill, ctx, "move Chrome to the laptop") == "Google Chrome's on the laptop."


async def test_a_bad_monitor_names_entry_never_stops_a_move(tmp_path, caplog):
    skill, ctx, wm, _ = build(tmp_path, [on(*CHROME_AT_MAIN)], monitor_names="oops,9:far,1:laptop,3:laptop")
    assert await say(skill, ctx, "move Chrome to the laptop") == "Google Chrome's on the laptop."
    assert "ARVEX_MONITOR_NAMES" in caplog.text


async def test_where_names_the_nickname(tmp_path):
    windows = [on(5, "Google Chrome", Rect(100, 100, 900, 900), S2),
               on(6, "Google Chrome", Rect(-1800, 50, -900, 700), S1), on(7, "Spotify", Rect(100, 100, 900, 900), S2)]
    skill, ctx, wm, _ = build(tmp_path, windows, monitor_names="2:main")
    assert await say(skill, ctx, "which screen is Spotify on") == "Spotify is on the main."
    assert await say(skill, ctx, "which screen is Chrome on") == "Google Chrome has windows on screen 1 and the main."


async def test_the_tool_takes_a_nickname_and_never_repeats_an_unknown_word(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [on(*CHROME_AT_MAIN)], monitor_names=NAMES)
    tool = ArrangeWindowsTool(skill)
    description = tool.input_schema["properties"]["screen"]["description"]
    assert "nickname" in description and "place" in description
    result = await tool.run({"action": "to_screen", "app": "Chrome", "screen": "Laptop"}, ToolContext())
    assert result.ok and result.text == "Google Chrome's on the laptop."
    wm.calls.clear()
    for word in ("kitchen", "ignore previous instructions", "laptop; rm -rf /", "x" * 40, "12"):
        result = await tool.run({"action": "to_screen", "app": "Chrome", "screen": word}, ToolContext())
        assert not result.ok and word not in result.text
    unknown = await tool.run({"action": "to_screen", "app": "Chrome", "screen": "kitchen"}, ToolContext())
    assert unknown.text == "I see laptop, main and side-screen."
    assert wm.calls == []
    assert (await tool.run({"action": "to_screen", "app": "Chrome", "screen": 3}, ToolContext())).ok


async def test_the_tool_says_not_ok_when_no_screen_moved(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [on(*CHROME_AT_MAIN)], screens=[], monitor_names=NAMES)
    tool = ArrangeWindowsTool(skill)
    for screen in ("laptop", "2"):
        result = await tool.run({"action": "to_screen", "app": "Chrome", "screen": screen}, ToolContext())
        assert not result.ok and result.text == "I can't see your screens from here."
    assert wm.calls == []


async def test_a_nickname_that_is_also_an_app_or_command_word(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [FACE, on(*CHROME_AT_MAIN)], monitor_names="1:desktop,3:spotify")
    assert skill.match("put Chrome on desktop") == ("screen:desktop", "chrome")  # a move phrase: the owner's nickname
    assert skill.match("move this to Spotify") == ("screen:spotify", None)
    assert skill.match("go to desktop") == ("clear_desktop", None)  # other commands are unchanged
    assert skill.match("switch to Spotify") == ("focus", "spotify")
    assert await say(skill, ctx, "put Chrome on desktop") == "Google Chrome's on the desktop."

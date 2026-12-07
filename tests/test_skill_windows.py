"""Switch, minimise and arrange windows (#69) with a fake window manager. No Windows needed."""

from types import SimpleNamespace

import pytest

from arvex.launcher import is_own_window
from arvex.monitors import Monitor
from arvex.skills import SkillContext, discover
from arvex.skills.apps import Apps
from arvex.skills.windows import NOTHING_BACK, NOTHING_IN_FRONT, ArrangeWindowsTool, WindowsSkill, pick_window
from arvex.tools import Tier, ToolContext
from arvex.tools.policy import ToolPolicy, deny_all
from arvex.winman import Rect, UnavailableWindowManager, Window, frame_adjust, half, target_front

from .test_apps import FakeWin, make_catalog

LEFT_SCREEN = Rect(-1920, 0, 0, 1040)  # a second monitor left of the main one
MAIN = Rect(0, 0, 2560, 1400)


def exe_path(name):
    return f"C:\\Apps\\{name}\\{name}.exe"  # one folder per app, like real installs


def win(handle, exe, title="t", minimised=False, work=MAIN, own=False):
    return Window(handle, exe_path(exe), title, minimised, False, Rect(10, 10, 500, 500), work, own)


SCREENS = [Monitor(1, -1920, 0, 1920, 1080), Monitor(2, 0, 0, 2560, 1440, primary=True),
           Monitor(3, 2560, 0, 1080, 1920)]  # left, main, portrait right
S1, S2, S3 = (Rect(m.x, m.y, m.x + m.width, m.y + m.height - 40) for m in SCREENS)

FACE = Window(1, "C:\\Python\\python.exe", "ARVEX", False, False, MAIN, MAIN, True)


class FakeWM:
    available = True

    def __init__(self, windows, focus_works=True, refuse=()):
        self.list = list(windows)
        self.calls = []
        self.focus_works = focus_works
        self.refuse = set(refuse)
        self.minimised = {w.handle for w in windows if w.minimised}

    def windows(self):
        return [Window(w.handle, w.exe, w.title, w.handle in self.minimised, w.maximised, w.rect, w.work_area, w.own)
                for w in self.list]

    def front(self):
        return self.windows()[0] if self.list else None

    def _do(self, what, handle, *rest):
        if handle in self.refuse:
            raise OSError("elevated")
        self.calls.append((what, handle, *rest))

    def focus(self, handle):
        self._do("focus", handle)
        self.minimised.discard(handle)
        return self.focus_works

    def minimise(self, handle):
        self._do("minimise", handle)
        self.minimised.add(handle)

    def restore(self, handle):
        self._do("restore", handle)
        self.minimised.discard(handle)

    def maximise(self, handle):
        self._do("maximise", handle)

    def place(self, handle, rect):
        self._do("place", handle, rect)

    def exists_minimised(self, handle):
        return handle in self.minimised and any(w.handle == handle for w in self.list)

    def work_area_at(self, x, y):
        m = next(m for m in SCREENS if m.x <= x < m.x + m.width and m.y <= y < m.y + m.height)
        return Rect(m.x, m.y, m.x + m.width, m.y + m.height - 40)  # the taskbar is left out


def build(tmp_path, windows, names=("Google Chrome", "VS Code", "Spotify"), enabled=None, paused=False,
          screens=SCREENS, monitor_names="", **kw):
    tmp_path.mkdir(parents=True, exist_ok=True)
    fake = FakeWin(targets={n: exe_path(n) for n in names})
    apps = Apps(make_catalog(tmp_path, list(names), win=fake))
    wm = FakeWM(windows, **kw)
    skill = WindowsSkill(wm, apps, screens=lambda: list(screens))
    assert skill.setup(SkillContext(settings=SimpleNamespace(monitor_names=monitor_names)))
    brain = SimpleNamespace(policy=ToolPolicy(enabled), confirm=deny_all, pause=SimpleNamespace(paused=paused))
    return skill, SkillContext(assistant=SimpleNamespace(brain=brain)), wm, fake


async def say(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(ctx, request)


def test_found_and_safe():
    assert WindowsSkill in discover()
    assert ArrangeWindowsTool.tier is Tier.SAFE and not ArrangeWindowsTool.untrusted


@pytest.mark.parametrize("text,request_", [
    ("ARVEX, switch to VS Code", ("focus", "vs code")), ("minimise everything", ("clear_desktop", None)),
    ("show the desktop", ("clear_desktop", None)), ("bring them back", ("restore_desktop", None)),
    ("put Chrome on the left", ("left", "chrome")), ("move it to the right", ("right", None)),
    ("maximise Chrome", ("maximise", "chrome")), ("minimise Chrome", ("minimise", "chrome")),
    ("minimise this", ("minimise", None)), ("put it on the left", ("left", None)), ("snap left", ("left", None))])
def test_phrases(tmp_path, text, request_):
    skill, *_ = build(tmp_path, [])
    assert skill.match(text) == request_


@pytest.mark.parametrize("text", ["switch to hologram", "restore my backup", "show me where that is",
                                  "put the kettle on", "switch to it", "show me the weather", "go to settings",
                                  "show me Spotify", "go to Chrome"])
def test_other_phrases_are_left_for_others(tmp_path, text):
    skill, *_ = build(tmp_path, [], names=("Google Chrome", "VS Code", "Spotify", "Weather", "Settings"))
    assert skill.match(text) is None  # no window open: "go to" and "show me" are someone else's


async def test_go_to_and_show_me_only_claim_an_app_with_a_window_open(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [FACE, win(5, "Spotify")], names=("Google Chrome", "Spotify", "Weather"))
    assert skill.match("show me the weather") is None
    assert skill.match("go to Chrome") is None
    assert await say(skill, ctx, "show me Spotify") == "Spotify is up."
    assert await say(skill, ctx, "go to Spotify") == "Spotify is up."


async def test_vs_code_finds_visual_studio_code(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [win(6, "Visual Studio Code")], names=("Visual Studio Code", "Spotify"))
    for text in ("switch to VS Code", "switch to vscode", "switch to Visual Studio Code"):
        assert await say(skill, ctx, text) == "Visual Studio Code is up.", text


async def test_switch_picks_the_most_recent_window_and_restores_it(tmp_path):
    windows = [FACE, win(5, "Spotify"), win(6, "VS Code", minimised=True), win(7, "VS Code")]
    skill, ctx, wm, _ = build(tmp_path, windows)
    assert await say(skill, ctx, "switch to VS Code") == "VS Code is up."
    assert wm.calls == [("focus", 6)]


async def test_windows_keeping_the_focus_is_said_honestly(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [win(6, "VS Code")], focus_works=False)
    assert await say(skill, ctx, "switch to VS Code") == \
        "VS Code is restored, but Windows kept the focus here."


async def test_not_running_offers_to_open_and_opens_only_after_yes(tmp_path):
    skill, ctx, wm, fake = build(tmp_path, [FACE])
    assert await say(skill, ctx, "switch to Spotify") == "Spotify isn't open. Want me to open it?"
    assert fake.started == []
    said = await say(skill, ctx, "yes please")
    assert [a.name for a in fake.started] == ["Spotify"] and said.startswith("Opening Spotify")
    await say(skill, ctx, "switch to Spotify")
    assert skill.match("what time is it") is None and skill.match("yes") is None  # the offer was cleared


async def test_two_close_matches_ask_which(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [win(3, "Chrome Beta"), win(4, "Chrome Dev")],
                              names=("Chrome Beta", "Chrome Dev"))
    question = await say(skill, ctx, "maximise chrome")
    assert question in ("Chrome Beta or Chrome Dev?", "Chrome Dev or Chrome Beta?")
    assert await say(skill, ctx, "the second one") in ("Chrome Beta's maximised.", "Chrome Dev's maximised.")
    assert wm.calls and wm.calls[0][0] == "maximise"


async def test_minimise_everything_skips_the_face_and_restores_exactly_those(tmp_path):
    windows = [FACE, win(5, "Spotify"), win(6, "VS Code"), win(7, "Google Chrome", minimised=True),
               win(8, "Google Chrome")]
    skill, ctx, wm, _ = build(tmp_path, windows, refuse={8})  # 8 is elevated
    assert await say(skill, ctx, "minimise everything") == "Desktop clear."
    assert [c for c in wm.calls if c[0] == "minimise"] == [("minimise", 5), ("minimise", 6)]
    wm.calls.clear()
    assert await say(skill, ctx, "bring them back") == "Windows back."
    assert wm.calls == [("restore", 6), ("restore", 5)]  # back to front: Spotify ends on top again
    assert await say(skill, ctx, "bring them back") == NOTHING_BACK


async def test_a_window_restored_by_hand_or_closed_is_left_alone(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [win(5, "Spotify"), win(6, "Google Chrome")])
    await say(skill, ctx, "show the desktop")
    wm.minimised.discard(5)
    wm.list = [w for w in wm.list if w.handle != 6]
    wm.calls.clear()
    assert await say(skill, ctx, "bring them back") == NOTHING_BACK and wm.calls == []


async def test_snap_uses_the_work_area_of_the_windows_own_monitor(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [FACE, win(5, "Google Chrome", work=LEFT_SCREEN)])
    assert await say(skill, ctx, "put Chrome on the right") == "Google Chrome's on the right."
    assert wm.calls == [("place", 5, Rect(-960, 0, 0, 1040))]


async def test_this_window_is_the_one_in_use_never_arvex(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [FACE, win(5, "Spotify")])
    assert await say(skill, ctx, "minimise this") == "Minimised."
    assert wm.calls == [("minimise", 5)]
    only_face, ctx2, *_ = build(tmp_path / "b", [FACE])
    assert await say(only_face, ctx2, "put it on the left") == NOTHING_IN_FRONT


async def test_the_tool_never_offers_or_shows_titles(tmp_path):
    secret = win(5, "Google Chrome", title="Inbox (3) - private@example.com")
    skill, ctx, wm, fake = build(tmp_path, [secret])
    tool = skill.tools()[0]
    result = await tool.run({"action": "left", "app": "chrome"}, ToolContext())
    assert result.text == "Google Chrome's on the left." and "Inbox" not in result.text
    assert (await tool.run({"action": "focus", "app": "spotify"}, ToolContext())).text == "Spotify isn't open."
    assert not (await tool.run({"action": "close"}, ToolContext())).ok
    assert fake.started == []


async def test_paused_or_switched_off_does_nothing(tmp_path):
    skill, ctx, wm, _ = build(tmp_path, [win(5, "Spotify")], paused=True)
    assert "paused" in await say(skill, ctx, "minimise everything") and wm.calls == []
    skill, ctx, wm, _ = build(tmp_path / "b", [win(5, "Spotify")], enabled={"open_app"})
    assert await say(skill, ctx, "minimise everything") == "Arranging windows is switched off." and wm.calls == []


async def test_off_windows_it_says_it_cant(tmp_path):
    skill = WindowsSkill(UnavailableWindowManager())
    assert skill.setup(SkillContext()) and skill.tools() == []
    assert await skill.run(SkillContext(), ("clear_desktop", None)) == "I can't do that on this machine."


def test_pure_helpers():
    assert half(LEFT_SCREEN, "left") == Rect(-1920, 0, -960, 1040)
    assert half(Rect(0, 0, 1081, 1920), "right") == Rect(540, 0, 1081, 1920)
    # Windows 10/11 adds an invisible 7 px border on the left, right and bottom
    assert frame_adjust(Rect(0, 0, 960, 1040), Rect(-7, 0, 967, 1047), Rect(0, 0, 960, 1040)) == \
        Rect(-7, 0, 967, 1047)
    assert target_front([FACE, win(9, "Spotify")]).handle == 9 and target_front([FACE]) is None
    assert pick_window([FACE], SimpleNamespace(exe=FACE.exe, install_dir="")) is None
    assert is_own_window("C:\\P\\pythonw.exe", "ARVEX screen 3") and not is_own_window("C:\\P\\python.exe", "notes")


# ---------------------------------------------------------------- between monitors (#238)


def on(handle, exe, rect, work, **kw):
    return Window(handle, exe_path(exe), "t", kw.get("minimised", False), kw.get("maximised", False), rect, work,
                  False)


@pytest.mark.parametrize("text,request_", [
    ("move Chrome to screen 2", ("screen:2", "chrome")), ("put this on screen three", ("screen:3", None)),
    ("ARVEX, move it to the next screen", ("screen:next", None)), ("move to screen 1", ("screen:1", None)),
    ("send Spotify to monitor 3", ("screen:3", "spotify")),
    ("put VS Code on the second screen", ("screen:2", "vs code")),
    ("which screen is Spotify on?", ("where", "spotify")), ("what monitor is Chrome on", ("where", "chrome"))])
def test_screen_phrases(tmp_path, text, request_):
    skill, *_ = build(tmp_path, [])
    assert skill.match(text) == request_


@pytest.mark.parametrize("text", ["move Chrome to screen twelve", "move the meeting to screen 2", "where is my phone",
                                  "where is Chrome", "which screen is it on", "put it on the big screen"])
def test_other_screen_phrases_are_left_alone(tmp_path, text):
    skill, *_ = build(tmp_path, [])  # nothing open, so "where is Chrome" is a question for Claude
    assert skill.match(text) is None


async def test_a_window_moves_keeping_its_size_and_spot(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [FACE, chrome])
    assert await say(skill, ctx, "move Chrome to screen 1") == "Google Chrome's on screen 1."
    (what, handle, rect), = wm.calls
    assert (what, handle) == ("place", 5) and (rect.width, rect.height) == (1000, 700)
    assert S1.left <= rect.left and rect.right <= S1.right and rect.bottom <= S1.bottom


async def test_too_big_for_the_target_is_shrunk_and_maximised_stays_maximised(tmp_path):
    wide = on(6, "VS Code", Rect(0, 0, 2560, 1400), S2, maximised=True)
    skill, ctx, wm, _ = build(tmp_path, [wide])
    assert await say(skill, ctx, "put VS Code on screen 3") == "VS Code's on screen 3."
    place, maximise = wm.calls
    assert place[2] == Rect(2560, 240, 3640, 1640) and maximise == ("maximise", 6)  # 1080 wide, middle of the portrait


async def test_next_screen_wraps_and_this_window_is_the_front_one(tmp_path):
    spot = on(7, "Spotify", Rect(2600, 100, 3500, 800), S3)
    skill, ctx, wm, _ = build(tmp_path, [FACE, spot])
    assert await say(skill, ctx, "move this to the next screen") == "It's on screen 1."
    assert wm.calls[0][2].left >= S1.left and wm.calls[0][2].right <= S1.right


async def test_already_there_missing_screen_one_screen_and_no_screens(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [chrome])
    assert await say(skill, ctx, "move Chrome to screen 2") == "Google Chrome is already on screen 2."
    assert await say(skill, ctx, "move Chrome to screen 4") == "I only see screens 1 to 3."
    single, ctx1, _, _ = build(tmp_path / "b", [chrome], screens=SCREENS[1:2])
    assert await say(single, ctx1, "move it to the next screen") == "I only see one screen."
    blind, ctx2, _, _ = build(tmp_path / "c", [chrome], screens=[])
    assert await say(blind, ctx2, "move Chrome to screen 1") == "I can't see your screens from here."
    assert wm.calls == []


async def test_a_minimised_window_lands_in_the_middle(tmp_path):
    hidden = on(8, "Spotify", Rect(-32000, -32000, -31840, -31973), S2, minimised=True)
    skill, ctx, wm, _ = build(tmp_path, [hidden])
    assert await say(skill, ctx, "move Spotify to screen 1") == "Spotify's on screen 1."
    rect = wm.calls[0][2]
    assert S1.left < rect.left and rect.right < S1.right


async def test_which_screen_and_where(tmp_path):
    windows = [FACE, on(5, "Google Chrome", Rect(100, 100, 900, 900), S2),
               on(6, "Google Chrome", Rect(-1800, 50, -900, 700), S1),
               on(7, "Google Chrome", Rect(0, 0, 10, 10), S2, minimised=True),
               on(8, "Spotify", Rect(2600, 100, 3500, 800), S3, minimised=True)]
    skill, ctx, wm, _ = build(tmp_path, windows)
    assert await say(skill, ctx, "which screen is Chrome on") == \
        "Google Chrome has windows on screens 1 and 2, and 1 minimised."
    assert await say(skill, ctx, "where's Spotify") == "Spotify is minimised."
    assert await say(skill, ctx, "what screen is VS Code on") == "VS Code isn't open."
    assert wm.calls == []  # looking never moves anything


async def test_the_tool_moves_and_answers_where(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [chrome])
    tool = ArrangeWindowsTool(skill)
    assert (await tool.run({"action": "to_screen", "app": "Chrome", "screen": "1"}, ToolContext())).text == \
        "Google Chrome's on screen 1."
    assert not (await tool.run({"action": "to_screen", "app": "Chrome", "screen": "big"}, ToolContext())).ok
    assert not (await tool.run({"action": "where"}, ToolContext())).ok
    wm.calls.clear()
    assert (await tool.run({"action": "where", "app": "Chrome"}, ToolContext())).text == "Google Chrome is on screen 2."


async def test_a_switched_off_tool_also_stops_the_voice_move(tmp_path):
    chrome = on(5, "Google Chrome", Rect(100, 200, 1100, 900), S2)
    skill, ctx, wm, _ = build(tmp_path, [chrome], enabled={"open_app"})  # arrange_windows not on the list
    assert await say(skill, ctx, "move Chrome to screen 1") == "Arranging windows is switched off."
    assert wm.calls == []

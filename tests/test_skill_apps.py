import asyncio
import logging
import sys
from types import SimpleNamespace

from arvex import apps as apps_module
from arvex.apps import App
from arvex.focus import RecentOpen
from arvex.skills import SkillContext, discover, find_skill
from arvex.skills import apps as skill_module
from arvex.skills.apps import Apps, AppsSkill, CloseAppTool, OpenAppTool
from arvex.tools import Tier, ToolContext
from arvex.tools.policy import ToolPolicy, deny_all

from .test_apps import FakeWin, make_catalog


async def yes(tool, args, tier):
    return True


def build(tmp_path, names=("Google Chrome", "Spotify"), procs=None, confirm=deny_all, enabled=None, paused=False):
    win = FakeWin(targets={n: f"C:\\Apps\\{n}.exe" for n in names}, procs=procs or {})
    skill = AppsSkill(win=win, folders=[])
    skill.apps = Apps(make_catalog(tmp_path, list(names), win=win))
    brain = SimpleNamespace(policy=ToolPolicy(enabled), confirm=confirm, pause=SimpleNamespace(paused=paused))
    return skill, SkillContext(assistant=SimpleNamespace(brain=brain)), win


async def say(skill, ctx, text):
    return await skill.run(ctx, skill.match(text))


def test_tiers():
    skill = AppsSkill()
    skill.apps = object()
    tools = {t.name: t for t in skill.tools()}
    assert tools["open_app"].tier is Tier.SAFE
    assert tools["close_app"].tier is Tier.CONFIRM
    assert "never files, websites or commands" in tools["open_app"].description


def test_found_automatically():
    assert AppsSkill in discover("arvex.skills")


def test_match_phrases():
    skill = AppsSkill()
    for text, want in [("open Chrome", ("open", "chrome")), ("Launch the Spotify app", ("open", "the spotify app")),
                       ("Please close Spotify", ("close", "spotify")), ("ARVEX, quit spotify.", ("close", "spotify")),
                       ("Hey ARVEX please open crome", ("open", "crome"))]:
        assert skill.match(text) == want
    for text in ["", "open", "what is the weather", "can you open the door and then close the window for me later",
                 "I opened it", "how do I close a file"]:
        assert skill.match(text) is None
    assert find_skill([skill], "open chrome") is not None


async def test_open_starts_found_app(tmp_path):
    skill, ctx, win = build(tmp_path)
    assert await say(skill, ctx, "open crome") == "Opening Google Chrome."
    assert [a.name for a in win.started] == ["Google Chrome"]


async def test_open_never_runs_free_text(tmp_path):
    skill, ctx, win = build(tmp_path)
    assert skill.match("open calc.exe /c format c:") is None  # no app by that name: it goes to Claude
    assert await skill.run(ctx, ("open", "calc exe c format c")) == "I can't find that app."
    assert win.started == []


async def test_pronouns_and_non_apps_reach_the_brain(tmp_path):
    skill, ctx, win = build(tmp_path)
    for text in ["close that", "open it", "Open YouTube on the other screen", "open the memory page"]:
        assert skill.match(text) is None, text
        assert find_skill([skill], text) is None, text
    assert skill.match("close spotify") == ("close", "spotify")


async def test_not_found_refreshes_then_finds(tmp_path):
    skill, ctx, win = build(tmp_path, names=("Spotify",))
    (tmp_path / "all" / "Zoom.lnk").write_text("")
    win.targets["Zoom"] = "C:\\z.exe"
    assert await skill.run(ctx, ("open", "zoom")) == "Opening Zoom."  # the tool path's lookup, as Claude uses it


async def test_open_off_stays_off(tmp_path):
    skill, ctx, win = build(tmp_path, enabled=frozenset({"close_app"}))
    assert "switched off" in await say(skill, ctx, "open spotify")
    assert win.started == []


async def test_tie_asks_then_second_one_picks(tmp_path):
    skill, ctx, win = build(tmp_path, names=("Chrome Beta", "Chrome Dev"))
    ask = await say(skill, ctx, "open chrome")
    assert ask in ("Chrome Beta or Chrome Dev?", "Chrome Dev or Chrome Beta?")
    pick = skill.match("the second one")
    assert pick[0] == "open"
    assert await skill.run(ctx, pick) == f"Opening {pick[1].name}."
    assert win.started[0].name == pick[1].name


async def test_tie_forgotten_after_other_speech(tmp_path):
    skill, ctx, win = build(tmp_path, names=("Chrome Beta", "Chrome Dev"))
    await say(skill, ctx, "open chrome")
    assert skill.match("what time is it") is None
    assert skill.match("the second one") is None


async def test_close_declined_by_default(tmp_path):
    skill, ctx, win = build(tmp_path, procs={"Spotify": [10]})
    assert "haven't closed Spotify" in await say(skill, ctx, "close spotify")
    assert win.closed == []


async def test_close_confirmer_sees_the_found_app(tmp_path):
    seen = []

    async def confirm(tool, args, tier):
        seen.append((tool.name, args, tier))
        return False

    skill, ctx, win = build(tmp_path, procs={"Spotify": [10]}, confirm=confirm)
    await say(skill, ctx, "close spotfy")
    assert seen == [("close_app", {"name": "Spotify"}, Tier.CONFIRM)]
    assert win.closed == []


async def test_close_confirmed_closes_politely(tmp_path):
    skill, ctx, win = build(tmp_path, procs={"Spotify": [10, 11]}, confirm=yes)

    def gone(pids):
        win.closed.append(pids)
        win.procs["Spotify"] = []
        return len(pids)

    win.ask_to_close = gone
    assert await say(skill, ctx, "quit spotify") == "Closed Spotify."
    assert win.closed == [[10, 11]]


async def test_close_still_open_is_honest(tmp_path, monkeypatch):
    skill, ctx, win = build(tmp_path, procs={"Spotify": [10]}, confirm=yes)
    monkeypatch.setattr(skill_module, "CLOSE_WAIT", 0.6)
    assert "still open" in await say(skill, ctx, "close spotify")
    assert win.closed == [[10]]


async def test_close_not_running(tmp_path):
    skill, ctx, win = build(tmp_path, confirm=yes)
    assert await say(skill, ctx, "close spotify") == "Spotify isn't running."
    assert win.closed == []


async def test_close_waits_for_the_list(tmp_path):
    skill, ctx, win = build(tmp_path, procs={"Spotify": [10]}, confirm=yes)
    skill.apps.catalog.ready.clear()
    assert "still listing" in await say(skill, ctx, "close spotify")
    assert win.closed == []


async def test_close_refuses_protected_program(tmp_path):
    skill, ctx, win = build(tmp_path, names=("Explorer",), confirm=yes)
    skill.apps.catalog.win.targets["Explorer"] = "C:\\Windows\\explorer.exe"
    skill.apps.catalog.refresh()
    win.procs["Explorer"] = [4]
    assert "won't close" in await say(skill, ctx, "close explorer")
    assert win.closed == []


async def test_paused_tools_do_nothing(tmp_path):
    skill, ctx, win = build(tmp_path, confirm=yes, paused=True)
    assert "paused" in await say(skill, ctx, "open spotify")
    assert win.started == []


async def test_no_brain_means_no_action(tmp_path):
    skill, _, win = build(tmp_path, confirm=yes)
    assert "can't do that" in await say(skill, SkillContext(), "open spotify")
    assert win.started == []


async def test_close_tool_cancelled_before_acting(tmp_path):
    skill, _, win = build(tmp_path, procs={"Spotify": [10]})
    ctx = ToolContext()
    ctx.cancelled.set()
    result = await CloseAppTool(skill.apps).run({"name": "spotify"}, ctx)
    assert result.text == "Stopped."
    assert win.closed == []


async def test_tools_results_and_logs(tmp_path, caplog):
    skill, _, win = build(tmp_path)
    ctx = ToolContext()
    with caplog.at_level(logging.INFO, logger="arvex.tools"):
        ok = await OpenAppTool(skill.apps).run({"name": "spotify"}, ctx)
    assert ok.ok and win.started
    assert "spotify" not in caplog.text.lower()
    assert not (await OpenAppTool(skill.apps).run({"name": "zzzzqq"}, ctx)).ok
    assert not (await CloseAppTool(skill.apps).run({"name": "zzzzqq"}, ctx)).ok


def test_off_without_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert AppsSkill().setup(SkillContext()) is False


async def test_setup_builds_list_in_background(tmp_path):
    folder = tmp_path / "menu"
    folder.mkdir()
    (folder / "Spotify.lnk").write_text("")
    skill = AppsSkill(win=FakeWin(targets={"Spotify": "C:\\s.exe"}), folders=[folder])
    assert skill.setup(SkillContext())
    assert skill.apps.catalog.find("spotify").kind == "one"  # names are there at once
    for _ in range(50):
        if skill.apps.catalog.ready.is_set():
            break
        await asyncio.sleep(0.05)
    assert skill.apps.catalog.apps[0].exe == "C:\\s.exe"
    assert [t.name for t in skill.tools()] == ["open_app", "close_app"]


# --- the app must really be in front (#868) -------------------------------------------------


def front_apps(tmp_path, front=None, works=True):
    skill, ctx, win = build(tmp_path)
    win.front, win.raise_to_front = front, works
    skill.apps = Apps(skill.apps.catalog, RecentOpen(), front_wait=0.0)
    return skill, ctx, win


async def test_open_says_opening_when_the_window_is_in_front(tmp_path):
    skill, ctx, win = front_apps(tmp_path)
    assert await say(skill, ctx, "open chrome") == "Opening Google Chrome."
    assert skill.apps.recent.current().name == "Google Chrome"


async def test_open_asks_windows_to_bring_it_forward_and_says_when_it_is_not(tmp_path):
    skill, ctx, win = front_apps(tmp_path, front="C:\\Other\\claude.exe", works=False)
    assert await say(skill, ctx, "open chrome") == "Google Chrome opened but isn't in front."
    assert [a.name for a in win.forward] == ["Google Chrome"]
    assert skill.apps.recent.current().name == "Google Chrome"  # still recorded: typing is then refused


async def test_open_that_windows_helps_to_front_counts_as_in_front(tmp_path):
    skill, ctx, win = front_apps(tmp_path, front="C:\\Other\\claude.exe", works=True)
    assert await say(skill, ctx, "open chrome") == "Opening Google Chrome."


async def test_failed_start_records_nothing(tmp_path):
    skill, ctx, win = front_apps(tmp_path)

    def boom(app):
        raise OSError("no")

    win.start = boom
    assert await say(skill, ctx, "open chrome") == "I couldn't open Google Chrome."
    assert skill.apps.recent.current() is None


async def test_a_failing_front_check_is_reported_not_raised(tmp_path):
    skill, ctx, win = front_apps(tmp_path)

    def boom():
        raise OSError("no")

    win.front_exe = boom
    assert await say(skill, ctx, "open chrome") == "Google Chrome opened but isn't in front."


async def test_open_tool_is_ok_when_opened_but_not_in_front(tmp_path):
    skill, _, win = front_apps(tmp_path, front="C:\\Other\\a.exe", works=False)
    result = await OpenAppTool(skill.apps).run({"name": "chrome"}, ToolContext())
    assert result.ok and result.text == "Google Chrome opened but isn't in front."


def test_chrome_profile_flag_is_passed_only_when_set(monkeypatch):
    calls = []
    monkeypatch.setattr(apps_module.subprocess, "Popen", lambda args, **kw: calls.append(args))
    started = []
    monkeypatch.setattr(apps_module.os, "startfile", started.append, raising=False)
    chrome = App("Google Chrome", "shortcut", "c.lnk", exe="C:\\x\\chrome.exe")
    other = App("Spotify", "shortcut", "s.lnk", exe="C:\\x\\spotify.exe")
    apps_module.RealWinApps("Profile 1").start(chrome)
    apps_module.RealWinApps("Profile 1").start(other)
    apps_module.RealWinApps("").start(chrome)
    apps_module.RealWinApps("bad;profile").start(chrome)
    assert calls == [["C:\\x\\chrome.exe", "--profile-directory=Profile 1"]]
    assert started == ["s.lnk", "c.lnk", "c.lnk"]


def test_the_faces_panel_is_never_an_app_even_with_control_panel_installed(tmp_path):
    """#2188: on a Windows PC "close the panel" (the voice gate's panel) went to the apps skill as Control Panel."""
    skill, _ctx, _win = build(tmp_path, names=("Control Panel", "Spotify"))
    for text in ("close the panel", "close panel", "open the page", "close this panel"):
        assert skill.match(text) is None, text
    assert skill.match("close control panel") == ("close", "control panel")  # by its name it still works

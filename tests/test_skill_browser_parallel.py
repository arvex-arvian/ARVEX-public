"""Parallel browser windows by voice and by tool (#1035): routes, which-window, queued yeses and the screen setting."""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from arvex.brain import BROWSER_PROMPT
from arvex.browser.pool import DONE, FILLING, STOPPED
from arvex.jobs import JobManager
from arvex.skills import SkillContext
from arvex.skills.browser import BrowserClickTool, BrowserFillTool, BrowserOpenTool, BrowserSkill, browser_tools
from arvex.tools import Tier, ToolContext
from arvex.tools.policy import ToolPolicy, deny_all

from .browser_fakes import FakeConnector, make_pool, make_session

FORM = {"fields": [{"label": "Title", "value": "x"}, {"label": "Hourly rate", "value": "30"}]}


def build(tmp_path, screens=(), face=None, jobs=None, say=None, monitors=(1, 2, 3, 4)):
    pool, page, fake = make_pool(screens=screens, face=face, say=say)
    skill = BrowserSkill(pool.primary, pool, available_screens=lambda: list(monitors))
    skill._saved = tmp_path / "screens.json"
    pool.screens = skill._screens  # as the real skill wires it
    brain = SimpleNamespace(policy=ToolPolicy(), confirm=deny_all, pause=SimpleNamespace(paused=False))
    ctx = SkillContext(assistant=SimpleNamespace(brain=brain, jobs=jobs, screens=None))
    skill._ctx = ctx
    return skill, ctx, pool, page, fake


async def say(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    result = await skill.run(ctx, request)
    return result if isinstance(result, str) else "".join([p async for p in result])


async def open_two(pool):
    await pool.open("upwork", "filling Upwork profile")
    await pool.open("fiverr", "filling Fiverr gig")


# Routing


def test_without_a_window_the_old_commands_are_unchanged(tmp_path):
    skill = build(tmp_path)[0]
    for text in ("what are you working on", "stop", "stop the fiverr one", "stop fiverr"):
        assert skill.match(text) is None, text
    assert skill.match("stop the browser") == ("stop", "")


async def test_status_stop_and_stop_one_only_while_a_window_is_open(tmp_path):
    skill, ctx, pool, page, _ = build(tmp_path)
    await open_two(pool)
    assert skill.match("what are you working on") == ("status", "")
    assert skill.match("ARVEX, stop the Fiverr one") == ("stop_one", "fiverr")
    assert skill.match("stop fiverr") == ("stop_one", "fiverr")
    assert skill.match("stop the fiverr window") == ("stop_one", "fiverr")
    assert skill.match("stop filling fiverr") == ("stop_one", "fiverr")
    assert skill.match("cancel the fiverr one") == ("stop_one", "fiverr")
    assert skill.match("stop the upwork one") == ("stop_one", "upwork")
    assert skill.match("stop") is None  # nothing is filling, so "stop" stays "stop talking"
    pool.get("upwork").state = FILLING
    assert skill.match("stop") == ("stop", "")


async def test_stop_phrases_for_other_things_fall_through(tmp_path):
    skill, _, pool, _, _ = build(tmp_path)
    await open_two(pool)
    for text in ("stop the music", "stop the timer", "stop the fiverr video", "stop the youtube video",
                 "stop talking", "stop the car", "cancel my meeting"):
        assert skill.match(text) is None, text


async def test_a_site_with_no_window_is_named_only_when_asked_as_a_window(tmp_path):
    skill, ctx, pool, _, _ = build(tmp_path)
    await open_two(pool)
    assert skill.match("stop github") is None
    assert await say(skill, ctx, "stop the github one") == (
        "I haven't got a GitHub window. I've got Upwork and Fiverr open.")


# Status, stop


async def test_status_without_claude_adds_other_jobs_but_not_its_own(tmp_path):
    jobs = JobManager()
    skill, ctx, pool, _, _ = build(tmp_path, jobs=jobs)
    await open_two(pool)

    async def forever():
        await asyncio.sleep(30)

    jobs.start_task("browser: filling Upwork", forever)
    jobs.start_task("build", forever)
    text = await say(skill, ctx, "what are you working on")
    await jobs.close()
    assert text.startswith("Two windows. Upwork: open, nothing to fill yet. Fiverr: open, nothing to fill yet.")
    assert text.endswith("One thing: the build is running.") and "filling Upwork" not in text


async def test_stop_one_then_all(tmp_path):
    skill, ctx, pool, page, fake = build(tmp_path)
    await open_two(pool)
    await pool.open("github", "reading")
    assert await say(skill, ctx, "stop the fiverr one") == "Stopped Fiverr. The window's still open."
    pool.get("upwork").state = FILLING
    assert await say(skill, ctx, "stop") == "Stopped all three windows. They're still open for you."
    assert pool.get("upwork").state == STOPPED and not page.closed


async def test_single_window_stop_keeps_the_old_lines(tmp_path):
    skill, ctx, pool, _, _ = build(tmp_path)
    await pool.open("upwork")
    assert await say(skill, ctx, "stop the browser") == "My browser wasn't doing anything."
    pool.primary.interrupted = (3, 6)
    assert await say(skill, ctx, "stop the browser") == "Stopped after 3 of 6 fields. The window's still open."


async def test_the_kill_switch_cancels_a_background_fill(tmp_path):
    jobs = JobManager()
    skill, ctx, pool, page, fake = build(tmp_path, jobs=jobs)
    pool.start_job = skill._start_job
    await open_two(pool)
    page.fill_delay = 0.05
    first = pool.get("upwork")
    pool.start_fill(first, [("Title", "x"), ("Hourly rate", "30")])
    await asyncio.sleep(0.01)
    assert await jobs.cancel_all() == 1  # what "stop everything" calls
    assert first.state == STOPPED


# Tools


async def test_open_two_by_tool_and_a_fourth_is_refused(tmp_path):
    skill, ctx, pool, _, fake = build(tmp_path)
    opener = BrowserOpenTool(pool.primary, pool)
    for site in ("upwork", "fiverr", "github"):
        assert (await opener.run({"site": site, "task": f"filling {site}"}, ToolContext())).ok
    result = await opener.run({"site": "gumroad", "task": "filling gumroad"}, ToolContext())
    assert not result.ok
    assert result.text == "I'm already running three windows: Upwork, Fiverr and GitHub. Say stop on one first."
    assert len(fake.opened) == 2


async def test_a_call_without_a_window_asks_which(tmp_path):
    skill, ctx, pool, page, fake = build(tmp_path)
    await open_two(pool)
    tools = {t.name: t for t in browser_tools(pool.primary, pool)}
    for name, args in (("browser_fill", FORM), ("browser_read", {}), ("browser_click", {"name": "Save draft"}),
                       ("browser_select", {"label": "Country", "option": "Sri Lanka"}), ("browser_screenshot", {})):
        result = await tools[name].run(args, ToolContext())
        assert not result.ok and result.text == "Which window: Upwork or Fiverr?", name
    assert not any(a[0] in ("fill", "click", "select") for a in page.actions)
    assert not any(a[0] in ("fill", "click", "select") for a in fake.opened[0][2].actions)


async def test_a_window_name_that_does_not_exist_runs_nothing(tmp_path):
    skill, ctx, pool, page, fake = build(tmp_path)
    await open_two(pool)
    result = await BrowserFillTool(pool.primary, pool).run({**FORM, "window": "github"}, ToolContext())
    assert not result.ok and result.text == "I haven't got a GitHub window. I've got Upwork and Fiverr open."
    assert not any(a[0] == "fill" for a in page.actions)


async def test_fill_with_two_windows_returns_at_once_and_finishes_later(tmp_path):
    spoken = []

    async def speak(line):
        spoken.append(line)
        return True

    skill, ctx, pool, page, fake = build(tmp_path, say=speak)
    await open_two(pool)
    page.fill_delay = 0.03
    result = await BrowserFillTool(pool.primary, pool).run({**FORM, "window": "Upwork"}, ToolContext())
    assert result.ok and result.text == "Filling 2 fields on Upwork in the background. I'll say when it's ready."
    assert not any(a[0] == "fill" for a in page.actions)  # not done yet
    assert pool.get("upwork").state == FILLING
    await asyncio.sleep(0.2)
    assert pool.get("upwork").state == DONE and spoken == ["Upwork's filled and waiting for you, sir."]


async def test_fill_with_one_window_is_still_in_the_turn(tmp_path):
    skill, ctx, pool, page, _ = build(tmp_path)
    await pool.open("upwork")
    result = await BrowserFillTool(pool.primary, pool).run(FORM, ToolContext())
    assert result.text.startswith("Filled 2 fields.") and pool.get("upwork").state == DONE
    assert [a[0] for a in page.actions if a[0] == "fill"] == ["fill", "fill"]


async def test_a_tool_cancelled_mid_fill_marks_the_window_stopped(tmp_path):
    skill, ctx, pool, page, _ = build(tmp_path)
    await pool.open("upwork")
    page.fill_delay = 0.05
    task = asyncio.create_task(BrowserFillTool(pool.primary, pool).run(FORM, ToolContext()))
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert pool.get("upwork").state == STOPPED


async def test_each_click_question_names_its_site_and_they_come_one_at_a_time(tmp_path):
    skill, ctx, pool, page, fake = build(tmp_path)
    await open_two(pool)
    asked, gate = [], asyncio.Event()

    async def confirm(tier, details):
        asked.append(details["describe"])
        if len(asked) == 1:
            await gate.wait()
        return True

    click = BrowserClickTool(pool.primary, pool)
    assert click.describe({"name": "Submit proposal", "window": "fiverr"}) == "Fiverr: press Submit proposal"
    tctx = ToolContext(confirm=confirm)
    assert click.tier_for({"name": "Submit proposal", "window": "fiverr"}) is Tier.SAFE  # asked inside run()
    a = asyncio.create_task(click.run({"name": "Submit proposal", "window": "upwork"}, tctx))
    await asyncio.sleep(0.01)
    b = asyncio.create_task(click.run({"name": "Submit proposal", "window": "fiverr"}, tctx))
    await asyncio.sleep(0.02)
    assert asked == ["Upwork: press Submit proposal"]  # the second waits; it never gets "one thing at a time"
    assert not any(x[0] == "click" for x in fake.opened[0][2].actions)  # and nothing is pressed before its yes
    gate.set()
    ra, rb = await a, await b
    assert asked == ["Upwork: press Submit proposal", "Fiverr: press Submit proposal"]
    assert ra.ok and rb.ok
    other = fake.opened[0][2]
    assert ("click", page.ref_of("Submit proposal")) in page.actions
    assert ("click", other.ref_of("Submit proposal")) in other.actions


async def test_a_declined_click_in_one_window_presses_nothing_there(tmp_path):
    skill, ctx, pool, page, fake = build(tmp_path)
    await open_two(pool)

    async def no(tier, details):
        return False

    result = await BrowserClickTool(pool.primary, pool).run(
        {"name": "Submit proposal", "window": "upwork"}, ToolContext(confirm=no))
    assert not result.ok and not any(a[0] == "click" for a in page.actions)
    assert (await BrowserClickTool(pool.primary, pool).run(
        {"name": "Submit proposal", "window": "upwork"}, ToolContext())).ok is False  # no way to ask: no click


async def test_a_click_question_nobody_answers_in_time_presses_nothing(tmp_path, monkeypatch):
    from arvex.browser import pool as pool_mod

    monkeypatch.setattr(pool_mod, "CONFIRM_WAIT", 0.02)
    skill, ctx, pool, page, fake = build(tmp_path)
    await open_two(pool)
    release = asyncio.Event()

    async def confirm(tier, details):
        await release.wait()
        return True

    click = BrowserClickTool(pool.primary, pool)
    tctx = ToolContext(confirm=confirm)
    first = asyncio.create_task(click.run({"name": "Submit proposal", "window": "upwork"}, tctx))
    await asyncio.sleep(0.005)
    second = await click.run({"name": "Submit proposal", "window": "fiverr"}, tctx)
    assert not second.ok and second.text == "Fiverr: no answer in time, so I didn't press Submit proposal."
    assert not any(a[0] == "click" for a in fake.opened[0][2].actions)
    release.set()
    await first


async def test_nothing_acts_on_a_window_while_it_is_filled_in_the_background(tmp_path):
    skill, ctx, pool, page, fake = build(tmp_path)
    await open_two(pool)
    fiverr = fake.opened[0][2]
    fiverr.fill_delay = 0.05
    tools = {t.name: t for t in browser_tools(pool.primary, pool)}
    assert (await tools["browser_fill"].run({**FORM, "window": "fiverr"}, ToolContext())).ok

    async def yes(tier, details):
        return True

    for name, args in (("browser_click", {"name": "Save draft"}), ("browser_select", {"label": "Country",
                                                                                     "option": "Sri Lanka"}),
                       ("browser_read", {}), ("browser_fill", FORM)):
        result = await tools[name].run({**args, "window": "fiverr"}, ToolContext(confirm=yes))
        assert not result.ok and result.text == "Fiverr is still being filled, so I've left that one.", name
    assert not any(a[0] in ("click", "select") for a in fiverr.actions)
    assert (await tools["browser_click"].run({"name": "Save draft", "window": "upwork"},
                                             ToolContext(confirm=yes))).ok  # the other window is free
    await asyncio.sleep(0.2)
    assert pool.get("fiverr").state == DONE
    assert (await tools["browser_click"].run({"name": "Save draft", "window": "fiverr"},
                                             ToolContext(confirm=yes))).ok


async def test_a_fill_started_while_a_click_waits_its_turn_stops_the_press(tmp_path):
    skill, ctx, pool, page, fake = build(tmp_path)
    await open_two(pool)
    fiverr = fake.opened[0][2]
    fiverr.fill_delay = 0.05
    tools = {t.name: t for t in browser_tools(pool.primary, pool)}

    async def yes(tier, details):
        return True

    await pool._ask_lock.acquire()  # another window's question is being asked
    click = asyncio.create_task(tools["browser_click"].run({"name": "Save draft", "window": "fiverr"},
                                                           ToolContext(confirm=yes)))
    await asyncio.sleep(0.01)
    assert (await tools["browser_fill"].run({**FORM, "window": "fiverr"}, ToolContext())).ok
    pool._ask_lock.release()
    result = await click
    assert not result.ok and result.text == "Fiverr is still being filled, so I've left that one."
    assert not any(a[0] == "click" for a in fiverr.actions)
    await asyncio.sleep(0.2)
    assert pool.get("fiverr").state == DONE


async def test_a_slow_yes_on_a_named_window_still_presses_through_the_brain(tmp_path, monkeypatch):
    from arvex.browser.pool import CONFIRM_WAIT
    from arvex.confirm import ANSWER_SECONDS
    from arvex.skills import browser as browser_mod

    from .test_tools import make

    monkeypatch.setattr(browser_mod.BrowserTool, "timeout", 0.05)  # a page step's own limit, shrunk for the test
    monkeypatch.setattr(browser_mod, "ACTION_SECONDS", 0.05)
    skill, ctx, pool, page, fake = build(tmp_path)
    await open_two(pool)
    _, brain = make([], BrowserClickTool(pool.primary, pool))

    async def slow_yes(tool, args, tier):
        await asyncio.sleep(0.2)  # longer than any page step: Dilshan answers late in the countdown
        return True

    brain.confirm = slow_yes
    out = await brain.run_tool("browser_click", {"name": "Submit proposal", "window": "fiverr"})
    assert out.status == "done", out.text
    other = fake.opened[0][2]
    assert ("click", other.ref_of("Submit proposal")) in other.actions
    assert BrowserClickTool.timeout > CONFIRM_WAIT + 2 * ANSWER_SECONDS  # the queue and two answer windows fit


async def test_a_page_that_hangs_before_the_question_presses_nothing(tmp_path, monkeypatch):
    from arvex.skills import browser as browser_mod

    monkeypatch.setattr(browser_mod, "ACTION_SECONDS", 0.02)
    skill, ctx, pool, page, fake = build(tmp_path)
    await open_two(pool)
    asked = []

    async def hang(name):
        await asyncio.sleep(1)

    async def yes(tier, details):
        asked.append(details)
        return True

    pool.get("fiverr").session.resolve_button = hang
    result = await BrowserClickTool(pool.primary, pool).run({"name": "Submit proposal", "window": "fiverr"},
                                                           ToolContext(confirm=yes))
    assert not result.ok and result.text == "Fiverr didn't answer in time, so I didn't press anything."
    assert asked == [] and not any(a[0] == "click" for a in fake.opened[0][2].actions)


async def test_each_window_checks_its_own_site_list(tmp_path):
    skill, ctx, pool, page, fake = build(tmp_path)
    await open_two(pool)
    fake.opened[0][2].url = "https://evil.example/"  # Fiverr's page was sent elsewhere
    tools = {t.name: t for t in browser_tools(pool.primary, pool)}
    refused = await tools["browser_read"].run({"window": "fiverr"}, ToolContext())
    assert not refused.ok and "isn't on my list" in refused.text
    page.url = "https://www.upwork.com/"
    assert (await tools["browser_read"].run({"window": "upwork"}, ToolContext())).ok  # Upwork is unaffected


async def test_voice_open_at_the_limit_says_the_limit(tmp_path):
    skill, ctx, pool, _, _ = build(tmp_path)
    for key in ("upwork", "fiverr", "github"):
        await pool.open(key, key)
    assert await say(skill, ctx, "open gumroad in your browser") == (
        "I'm already running three windows: Upwork, Fiverr and GitHub. Say stop on one first.")


# Screens


@pytest.mark.parametrize("text, numbers", [
    ("use screens 3 and 4 for your browser", [3, 4]),
    ("ARVEX, use screens three and four for your browser", [3, 4]),
    ("use screen three for your browser", [3]),
    ("put your browser on screens three and four", [3, 4]),
    ("open your browser windows on screen four", [4]),
    ("use screens 2 3 and 4 for your browser", [2, 3, 4]),
])
def test_screen_phrases(tmp_path, text, numbers):
    assert build(tmp_path)[0].match(text) == ("screens", numbers)


@pytest.mark.parametrize("text", [
    "use screen three for your face", "which screens is your browser on?", "should I use screens three and four?",
    "how many screens can your browser use?", "use screens three and four", "move to screen three",
])
def test_not_screen_phrases(tmp_path, text):
    assert build(tmp_path)[0].match(text) is None


async def test_screens_are_saved_without_touching_the_face_choice(tmp_path):
    skill, ctx, pool, _, _ = build(tmp_path, face=2)
    (tmp_path / "screens.json").write_text(json.dumps({"face": 2, "screens": "all"}), encoding="utf-8")
    assert await say(skill, ctx, "use screens three and four for your browser") == (
        "Right. My browser windows will open on screens three and four.")
    assert json.loads((tmp_path / "screens.json").read_text(encoding="utf-8")) == {
        "face": 2, "screens": "all", "browser": [3, 4]}
    assert pool.screen_for(0) == 3 and pool.screen_for(1) == 4
    assert not (tmp_path / ".env").exists()


async def test_screens_say_the_open_ones_stay_put(tmp_path):
    skill, ctx, pool, _, _ = build(tmp_path, face=2)
    await pool.open("upwork")
    said = await say(skill, ctx, "use screen three for your browser")
    assert said == "Right. My browser windows will open on screen three. The open ones stay where they are."


async def test_the_face_screen_is_never_used(tmp_path):
    skill, ctx, pool, _, _ = build(tmp_path, face=2)
    assert await say(skill, ctx, "use screens two and three for your browser") == (
        "Screen two has my face on it, so I'll use screen three only.")
    assert pool.screen_list() == [3]
    other, ctx2, pool2, _, _ = build(tmp_path / "x", face=2)
    assert await say(other, ctx2, "use screen two for your browser") == (
        "That's my face's screen, so I've left the setting as it was.")
    assert not (tmp_path / "x" / "screens.json").exists()


async def test_a_missing_screen_leaves_the_setting_alone(tmp_path):
    skill, ctx, pool, _, _ = build(tmp_path, face=2, monitors=(1, 2, 3))
    assert await say(skill, ctx, "use screens three and four for your browser") == (
        "I can only find three screens, so I've left the setting as it was.")
    assert not (tmp_path / "screens.json").exists() and pool.screen_list() == []


async def test_unreadable_screens_leave_the_setting_alone(tmp_path):
    skill, ctx, pool, _, _ = build(tmp_path, monitors=())
    assert "can't see your screens" in await say(skill, ctx, "use screen three for your browser")
    assert not (tmp_path / "screens.json").exists()


async def test_a_saved_list_is_used_after_a_restart(tmp_path):
    (tmp_path / "screens.json").write_text(json.dumps({"browser": [3, 4, "x", 0, 12]}), encoding="utf-8")
    skill = build(tmp_path)[0]
    assert skill._screens() == [3, 4]


async def test_without_a_list_the_old_setting_is_used(tmp_path):
    skill = build(tmp_path)[0]
    assert skill._screens() == []
    skill._env_screen = 4
    assert skill._screens() == [4]


# Safety rules that did not change


def test_tools_keep_their_tiers_and_the_new_arguments_are_optional(tmp_path):
    session, _ = make_session()
    tools = {t.name: t for t in browser_tools(session, make_pool()[0])}
    assert all(t.tier is Tier.SAFE for t in tools.values())
    assert tools["browser_click"].tier_for({"name": "Submit"}) is Tier.CONFIRM
    for tool in tools.values():
        assert "window" in tool.input_schema["properties"] or tool.name == "browser_open"
        assert "window" not in tool.input_schema.get("required", [])
    assert "task" in tools["browser_open"].input_schema["properties"]
    assert tools["browser_open"].input_schema["required"] == ["site"]


def test_the_prompt_tells_claude_to_name_the_window():
    assert "name the window by its site" in BROWSER_PROMPT


def test_no_extra_connector_means_no_second_window(tmp_path):
    skill = BrowserSkill(make_session()[0])
    assert skill.pool.connector is None
    assert FakeConnector().opened == []

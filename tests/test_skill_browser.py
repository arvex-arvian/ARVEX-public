"""ARVEX's browser skill and tools (#893): voice commands, the gate, and a full Claude turn with fakes."""

from __future__ import annotations

import datetime as dt
import itertools
from types import SimpleNamespace

import pytest

from arvex.brain import BROWSER_PROMPT, Brain
from arvex.confirm import SpokenConfirmer
from arvex.skills import SkillContext, discover
from arvex.skills.browser import (
    IDLE,
    NOT_LISTED,
    STARTING,
    BrowserClickTool,
    BrowserFillTool,
    BrowserReadTool,
    BrowserSkill,
    browser_sites,
    browser_tools,
    find_site,
)
from arvex.skills.web import UNKNOWN
from arvex.tools import Tier, ToolContext, ToolRegistry
from arvex.tools.policy import ToolPolicy, deny_all
from arvex.vault.redact import REDACTOR

from .browser_fakes import FakePage, make_session
from .fakes import FakeClient, tool_round
from .test_email_send import FakeIO

NOW = dt.datetime(2026, 10, 28, 9, 30)
IDS = itertools.count(1)


def build(page=None, confirm=deny_all, enabled=None, paused=False):
    session, page = make_session(page)
    skill = BrowserSkill(session)
    brain = SimpleNamespace(policy=ToolPolicy(enabled), confirm=confirm, pause=SimpleNamespace(paused=paused))
    return skill, SkillContext(assistant=SimpleNamespace(brain=brain)), session, page


async def say(skill, ctx, text):
    result = await skill.run(ctx, skill.match(text))
    if isinstance(result, str):
        return result
    return "".join([piece async for piece in result])


def test_found_automatically_and_off_without_windows():
    assert BrowserSkill in discover("arvex.skills")
    assert BrowserSkill(make_session()[0]).setup(SkillContext()) is True


def test_tools_and_tiers():
    session, _ = make_session()
    tools = {t.name: t for t in browser_tools(session)}
    assert set(tools) == {"browser_open", "browser_read", "browser_fill", "browser_select", "browser_click",
                          "browser_screenshot"}
    assert all(t.tier is Tier.SAFE for t in tools.values())
    assert tools["browser_open"].untrusted is False
    assert all(t.untrusted for n, t in tools.items() if n != "browser_open")
    assert tools["browser_click"].tier_for({"name": "Submit"}) is Tier.CONFIRM
    assert tools["browser_click"].tier_for({"name": "Next"}) is Tier.SAFE


def test_match_needs_your_browser():
    skill = BrowserSkill(make_session()[0])
    assert skill.match("ARVEX, open Upwork in your browser") == ("open", "upwork")
    assert skill.match("open github in your own browser") == ("open", "github")
    assert skill.match("go to gmail in your chrome") == ("open", "gmail")
    assert skill.match("use your browser to open GitHub") == ("open", "github")
    assert skill.match("stop the browser") == ("stop", "")
    assert skill.match("stop filling the form") == ("stop", "")
    for text in ("open YouTube", "open Spotify in the browser", "open Chrome", "can you fill forms?",
                 "is your browser open?", "why did the browser stop?", "how do I fill this form?",
                 "did you fill it?", "stop the music", "stop the timer", "stop", "fill this form"):
        assert skill.match(text) is None, text


def test_sites_list_and_extra_sites():
    sites = browser_sites("")
    assert "github" in sites and "upwork" not in sites
    sites = browser_sites("upwork, fiverr, nope, Acme=https://acme.example/, Bad=http://bad.example/")
    assert {"upwork", "fiverr", "acme"} <= set(sites) and "bad" not in sites and "nope" not in sites
    assert find_site("the office dashboard", sites).key == "office_dashboard"
    assert find_site("the office", sites) is None  # plain "the office" is ARVEX HQ (#1175)
    assert find_site("Upwork", browser_sites("")).key == "upwork"  # known, even when not listed
    assert find_site("myspace", sites) is None


async def test_open_by_voice():
    skill, ctx, session, page = build()
    assert await say(skill, ctx, "open upwork in your browser") == STARTING + " Upwork is open in my browser."
    assert page.actions == [("goto", "https://www.upwork.com/")]
    assert await say(skill, ctx, "open github in your browser") == "GitHub is open in my browser."


async def test_open_not_on_the_list_or_unknown():
    session, page = make_session(sites=browser_sites(""))
    skill = BrowserSkill(session)
    ctx = SkillContext(assistant=SimpleNamespace(brain=SimpleNamespace(
        policy=ToolPolicy(), confirm=deny_all, pause=SimpleNamespace(paused=False))))
    assert await say(skill, ctx, "open upwork in your browser") == NOT_LISTED.format(site="Upwork")
    assert await say(skill, ctx, "open myspace in your browser") == UNKNOWN
    assert page.actions == []


async def test_open_respects_the_gate():
    skill, ctx, _, page = build(enabled=frozenset())
    assert await say(skill, ctx, "open upwork in your browser") == "My browser is switched off."
    skill, ctx, _, page = build(paused=True)
    assert "paused" in await say(skill, ctx, "open upwork in your browser")
    assert page.actions == []


async def test_missing_chrome_is_one_line_and_arvex_carries_on():
    from arvex.browser.session import NO_CHROME, BrowserSession, BrowserUnavailable

    async def connect():
        raise BrowserUnavailable(NO_CHROME)

    skill = BrowserSkill(BrowserSession(make_session()[0].sites, connect))
    ctx = build()[1]
    assert await say(skill, ctx, "open upwork in your browser") == STARTING + " " + NO_CHROME
    result = await browser_tools(skill.browser)[0].run({"site": "upwork"}, ToolContext())
    assert result.text == NO_CHROME and not result.ok


async def test_stop_the_browser():
    skill, ctx, session, _ = build()
    assert await say(skill, ctx, "stop the browser") == IDLE
    session.interrupted = (3, 6)
    assert await say(skill, ctx, "stop the browser") == "Stopped after 3 of 6 fields. The window's still open."
    session.interrupted = (0, 6)
    assert await say(skill, ctx, "stop browsing") == "Stopped. The window's still open."


async def test_read_redacts_and_marks_sensitive_fields():
    session, page = make_session()
    await session.open("upwork")
    REDACTOR.learn("s3cret-token-value")
    try:
        page.text = "Welcome back. Your key is s3cret-token-value."
        result = await BrowserReadTool(session).run({}, ToolContext())
    finally:
        REDACTOR.clear()
    assert "s3cret-token-value" not in result.text
    assert "- Password [password] (sensitive" in result.text
    assert "Buttons: Save draft, Submit proposal, Continue" in result.text


async def test_fill_describe_names_two_labels():
    session, _ = make_session()
    await session.open("upwork")
    tool = BrowserFillTool(session)
    args = {"fields": [{"label": "Title", "value": "x"}, {"label": "Hourly rate", "value": "30"},
                       {"label": "Country", "value": "Sri Lanka"}]}
    assert tool.describe(args) == "Fill 3 fields on Upwork: Title, Hourly rate and so on"
    assert "30" not in tool.describe(args)


async def test_risky_click_without_a_confirm_hook_clicks_nothing():
    session, page = make_session()
    await session.open("upwork")
    result = await BrowserClickTool(session).run({"name": "submit"}, ToolContext())
    assert not result.ok and not any(a[0] == "click" for a in page.actions)


async def test_safe_name_that_resolves_to_a_risky_button_asks():
    page = FakePage(buttons=[{"name": "Continue and pay"}])
    session, _ = make_session(page)
    await session.open("upwork")
    asked = []

    async def no(tier, details):
        asked.append((tier, details["describe"]))
        return False

    result = await BrowserClickTool(session).run({"name": "continue"}, ToolContext(confirm=no))
    assert asked == [(Tier.CONFIRM, "Press Continue and pay on Upwork")]
    assert not result.ok and not any(a[0] == "click" for a in page.actions)


# A whole Claude turn: the gate, taint and the spoken questions


def turn_rig(*answers):
    session, page = make_session()
    registry = ToolRegistry()
    for tool in browser_tools(session):
        registry.register(tool)
    io = FakeIO(*answers)
    return session, page, registry, io


async def run_turn(registry, io, *rounds):
    client = FakeClient([*(tool_round(*r) for r in rounds), ["Done."]])
    brain = Brain(client, model="claude-opus-5-5", tools=registry, policy=ToolPolicy(), confirm=SpokenConfirmer(io))
    reply = "".join([p async for p in brain.reply("fill the form", now=NOW)])
    return client, reply, brain


def call(tool, **args):
    return SimpleNamespace(type="tool_use", id=f"b{next(IDS)}", name=tool, input=args)


async def test_prompt_mentions_the_browser_only_when_loaded():
    _, _, registry, _ = turn_rig()
    assert BROWSER_PROMPT.format(user_name="Dilshan") in Brain(FakeClient(), "m", tools=registry).system
    assert "browser_ tools" not in Brain(FakeClient(), "m", tools=ToolRegistry()).system


async def test_fill_after_a_read_asks_once_then_fills():
    session, page, registry, io = turn_rig("yes")
    await session.open("upwork")
    await run_turn(registry, io, [call("browser_read")],
                   [call("browser_fill", fields=[{"label": "Title", "value": "Logo design"},
                                                 {"label": "Hourly rate", "value": "30"}])])
    assert io.asked == ["Fill 2 fields on Upwork: Title, Hourly rate. Shall I go ahead?"]
    assert ("fill", page.ref_of("Title"), "Logo design") in page.actions


async def test_fill_after_a_read_with_no_answer_fills_nothing():
    session, page, registry, io = turn_rig()
    await session.open("upwork")
    await run_turn(registry, io, [call("browser_read")],
                   [call("browser_fill", fields=[{"label": "Title", "value": "x"}])])
    assert len(io.asked) == 1
    assert not any(a[0] == "fill" for a in page.actions)


async def test_submit_after_a_read_needs_the_full_phrase_for_the_real_button():
    session, page, registry, io = turn_rig("yes, do it", "yes")
    await session.open("upwork")
    await run_turn(registry, io, [call("browser_read")], [call("browser_click", name="submit")])
    assert io.asked[0].startswith("Press submit on Upwork. That can't be undone")
    assert io.asked[1].startswith("Press Submit proposal on Upwork. That can't be undone")
    assert not any(a[0] == "click" for a in page.actions)


async def test_submit_with_both_full_phrases_is_pressed():
    session, page, registry, io = turn_rig("yes, do it", "yes, do it")
    await session.open("upwork")
    await run_turn(registry, io, [call("browser_read")], [call("browser_click", name="submit")])
    assert ("click", page.ref_of("Submit proposal")) in page.actions


async def test_same_risky_name_is_asked_once():
    session, page, registry, io = turn_rig("yes, do it")
    await session.open("upwork")
    await run_turn(registry, io, [call("browser_read")], [call("browser_click", name="Submit proposal")])
    assert len(io.asked) == 1
    assert ("click", page.ref_of("Submit proposal")) in page.actions


async def test_view_only_click_needs_no_question():
    session, page, registry, io = turn_rig()
    await session.open("upwork")
    await run_turn(registry, io, [call("browser_click", name="Show more")])
    assert io.asked == []
    assert ("click", page.ref_of("Show more")) in page.actions


async def test_any_other_click_asks_first_even_before_a_read():
    session, page, registry, io = turn_rig()
    await session.open("upwork")
    await run_turn(registry, io, [call("browser_click", name="Continue")])
    assert io.asked == ["Press Continue on Upwork. Shall I go ahead?"]
    assert not any(a[0] == "click" for a in page.actions)


async def test_other_click_with_a_yes_is_pressed_once_asked():
    session, page, registry, io = turn_rig("yes")
    await session.open("upwork")
    await run_turn(registry, io, [call("browser_click", name="Save draft")])
    assert len(io.asked) == 1
    assert ("click", page.ref_of("Save draft")) in page.actions


@pytest.mark.parametrize("name", ["Place order", "Publish", "Sign in", "Continue with Google", "Confirm", "Pay now",
                                  "Delete", "Post job", "Checkout", "Authorize", "Log in"])
def test_reviewer_buttons_always_ask(name):
    session, _ = make_session()
    click = next(t for t in browser_tools(session) if t.name == "browser_click")
    assert click.tier_for({"name": name}) is Tier.CONFIRM


async def test_view_only_name_that_resolves_to_another_button_asks():
    page = FakePage(buttons=[{"name": "More options and delete"}])
    session, _ = make_session(page)
    await session.open("upwork")
    asked = []

    async def no(tier, details):
        asked.append(details["describe"])
        return False

    result = await BrowserClickTool(session).run({"name": "more"}, ToolContext(confirm=no))
    assert asked == ["Press More options and delete on Upwork"]
    assert not result.ok and not any(a[0] == "click" for a in page.actions)


def test_the_skill_keeps_the_base_session_method():
    # Its browser lives in .browser: an attribute named .session hid Skill.session(), so every phone request
    # logged "'BrowserSession' object is not callable" (29 Oct).
    skill = BrowserSkill(make_session()[0])
    assert callable(skill.session)
    assert skill.session(SkillContext(), "how's the office?") is None

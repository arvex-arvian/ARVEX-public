from types import SimpleNamespace

import pytest

from arvex.apps import chrome_tab_args
from arvex.skills import SkillContext, discover
from arvex.skills.hq import FAILED, NO_CHROME, NO_PROFILE, NO_URL, HqSkill, hq_base, hq_tab, hq_url
from arvex.skills.web import WebSkill
from arvex.tools.policy import ToolPolicy, deny_all

BASE = "https://pc.example-tail.ts.net/hq/"
EXE = r"C:\Chrome\chrome.exe"


def build(base=BASE, profile="Profile 1", chrome=EXE, enabled=None, paused=False, fail=None):
    started = []

    def start(args):
        if fail:
            raise fail
        started.append(args)

    skill = HqSkill(start=start, chrome=lambda: chrome, base=base, profile=profile)
    brain = SimpleNamespace(policy=ToolPolicy(enabled), confirm=deny_all, pause=SimpleNamespace(paused=paused))
    return skill, SkillContext(assistant=SimpleNamespace(brain=brain)), started


async def say(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    return await skill.run(ctx, request)


def test_found_automatically_and_asked_before_web():
    assert HqSkill in discover("arvex.skills")
    assert HqSkill.order < WebSkill.order


@pytest.mark.parametrize("text,tab", [
    ("open the office", "map"), ("Open HQ", "map"), ("open H Q", "map"), ("open age queue", "map"),
    ("show the map", "map"), ("show live", "live"), ("show work", "work"), ("show me the work tab", "work"),
    ("show jobs", "jobs"), ("open the jobs tab", "jobs"), ("open office jobs", "jobs"), ("open HQ jobs", "jobs"),
    ("open office live", "live"), ("open the live tab", "live"), ("ARVEX, please open HQ work", "work"),
    ("show HQ usage", "usage"), ("open HQ usage", "usage"), ("show me the HQ usage tab", "usage"),
    ("ARVEX, open H Q usage", "usage"),
])
def test_phrase_to_tab(text, tab):
    request = build()[0].match(text)
    assert request is not None and hq_tab(request) == (tab, True)


@pytest.mark.parametrize("text", ["open google maps", "show me the weather", "open Chrome", "open the office app",
                                  "open YouTube", "what is the office", "show the dashboard", "open",
                                  "open office", "open the office dashboard", "open office usage", "open usage",
                                  "show usage", "open the usage tab", "open office weather",
                                  "open office earnings dashboard", "open office bugs"])
def test_other_commands_are_left_alone(text):
    assert build()[0].match(text) is None


@pytest.mark.parametrize("text,tab", [
    ("open HQ inbox", "inbox"), ("show HQ charts", "charts"), ("open office earnings", "earn"),
    ("open HQ earn", "earn"), ("open HQ earnings", "earn"), ("show HQ videos", "videos"),
    ("open the office videos", "videos"), ("show HQ team", "team"), ("open HQ tickets", "tickets"),
    ("show HQ watch", "watch"), ("open HQ bug watch", "watch"), ("open office tree", "tree"),
    ("show HQ tree", "tree"), ("open HQ office tree", "tree"), ("show the HQ summary tab", "summary"),
    ("open HQ sum", "summary"), ("show H Q cards", "cards"), ("open the office cards page", "cards"),
])
def test_new_tabs_open_with_the_hq_or_office_prefix(text, tab):
    request = build()[0].match(text)
    assert request is not None and hq_tab(request) == (tab, True)


@pytest.mark.parametrize("text", ["show inbox", "open the inbox", "open videos", "show videos", "open earnings",
                                  "open earn", "show the summary", "show summary", "open sum", "show charts",
                                  "show team", "open tree", "show cards", "show watch", "open bug watch",
                                  "watch the build", "watch youtube", "open the gallery", "show gallery"])
def test_new_tab_names_alone_are_left_to_other_skills(text):
    assert build()[0].match(text) is None


@pytest.mark.parametrize("tab", ["inbox", "charts", "earn", "videos", "team", "tickets", "watch", "tree", "summary",
                                 "cards", "gallery"])
def test_each_new_tab_has_a_deep_link(tab):
    assert hq_tab(f"hq {tab}") == (tab, True)
    assert hq_url(BASE, tab) == f"{BASE}#{tab}"


@pytest.mark.parametrize("text,said,tab", [
    ("open HQ earnings", "Opening HQ on earnings.", "earn"), ("open office earn", "Opening HQ on earnings.", "earn"),
    ("show HQ earn", "Opening HQ on earnings.", "earn"),  # #1125
    ("open office earnings", "Opening HQ on earnings.", "earn"),
    ("open HQ sum", "Opening HQ on summary.", "summary"), ("open HQ inbox", "Opening HQ on inbox.", "inbox"),
    *((text, "Opening HQ on gallery.", "gallery") for text in  # #2013
      ("open HQ gallery", "show the HQ gallery", "open office gallery", "show HQ gallery tab")),
])
async def test_reply_uses_a_readable_tab_name(text, said, tab):
    skill, ctx, started = build()
    assert await say(skill, ctx, text) == said
    assert started == [[EXE, "--profile-directory=Profile 1", f"{BASE}#{tab}"]]


async def test_unknown_tab_opens_the_map_and_says_so():
    skill, ctx, started = build()
    said = await say(skill, ctx, "open HQ weather")
    assert said == "HQ has no tab by that name, so I've opened the map."
    assert started == [[EXE, "--profile-directory=Profile 1", BASE + "#map"]]


@pytest.mark.parametrize("tab,text", [("map", "open the office"), ("live", "show live"), ("work", "show work"),
                                       ("usage", "show HQ usage"), ("jobs", "show jobs")])
async def test_opens_the_tab_in_the_personal_profile(tab, text):
    skill, ctx, started = build()
    assert await say(skill, ctx, text) == f"Opening HQ on {tab}."
    assert started == [[EXE, "--profile-directory=Profile 1", f"{BASE}#{tab}"]]


@pytest.mark.parametrize("text,tab", [("open HQ live", "live"), ("open the office", "map")])
async def test_live_parity_phrases_stay_pinned(text, tab):
    # #1125: LIVE gained refresh, jump links and bar tips; the phrases that open it don't change
    skill, ctx, started = build()
    assert await say(skill, ctx, text) == f"Opening HQ on {tab}."
    assert started == [[EXE, "--profile-directory=Profile 1", f"{BASE}#{tab}"]]


@pytest.mark.parametrize("text,tab,said", [("open HQ charts", "charts", "charts"),
                                           ("open HQ earnings", "earn", "earnings")])
async def test_charts_and_earn_parity_phrases_stay_pinned(text, tab, said):
    # #1125: CHARTS gained the usage links and EARN the big goals; the phrases that open them don't change
    skill, ctx, started = build()
    assert await say(skill, ctx, text) == f"Opening HQ on {said}."
    assert started == [[EXE, "--profile-directory=Profile 1", f"{BASE}#{tab}"]]


@pytest.mark.parametrize("profile", ["", "  ", "--user-data-dir=x", "a/b", "x" * 80])
async def test_never_opens_without_a_valid_profile(profile):
    skill, ctx, started = build(profile=profile)
    assert await say(skill, ctx, "open HQ") == NO_PROFILE
    assert started == []


async def test_no_chrome_opens_nothing_not_even_the_default_browser():
    skill, ctx, started = build(chrome=None)
    assert await say(skill, ctx, "open HQ") == NO_CHROME
    assert started == []


@pytest.mark.parametrize("base", [None, "", "http://pc.x.ts.net/hq/", "https://evil.example.com/hq/",
                                  "https://user@pc.x.ts.net/", "https://pc.x.ts.net/#live", "javascript:alert(1)"])
async def test_needs_a_tailnet_https_address(base):
    skill, ctx, started = build(base=base)
    assert await say(skill, ctx, "open HQ") == NO_URL
    assert started == []


async def test_launch_failure_pause_and_switched_off():
    skill, ctx, started = build(fail=OSError("no"))
    assert await say(skill, ctx, "open HQ") == FAILED
    skill, ctx, started = build(paused=True)
    assert "paused" in await say(skill, ctx, "open HQ") and started == []
    skill, ctx, started = build(enabled=frozenset({"open_app"}))
    assert "switched off" in await say(skill, ctx, "open HQ") and started == []


def test_url_helpers():
    assert hq_base(BASE) == BASE
    assert hq_url(BASE, "live") == BASE + "#live"
    with pytest.raises(ValueError):
        hq_url(BASE, "x; calc")  # the tab never comes from spoken words


def test_chrome_tab_args_refuses_instead_of_defaulting():
    url = "https://a.ts.net/#map"
    assert chrome_tab_args(EXE, url, "Default") == [EXE, "--profile-directory=Default", url]
    for profile in ("", "--x"):
        with pytest.raises(ValueError):
            chrome_tab_args(EXE, url, profile)
    with pytest.raises(ValueError):
        chrome_tab_args(EXE, "http://a.ts.net/", "Default")

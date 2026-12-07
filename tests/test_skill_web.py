import logging
import sys
import time
from types import SimpleNamespace

import pytest

from arvex.skills import SkillContext, discover, find_skill
from arvex.skills import web as web_module
from arvex.skills.apps import Apps, AppsSkill
from arvex.skills.web import SITES, OpenSiteTool, Web, WebSkill, build_url, find_site, is_allowed
from arvex.tools import Tier, ToolContext
from arvex.tools.policy import ToolPolicy, deny_all

from .test_apps import FakeWin, make_catalog


class FakeBrowser:
    def __init__(self, fail=None):
        self.urls = []
        self.fail = fail

    def open(self, url):
        if self.fail:
            raise self.fail
        self.urls.append(url)


def build(confirm=deny_all, enabled=None, paused=False, browser=None):
    browser = browser or FakeBrowser()
    skill = WebSkill(browser=browser)
    brain = SimpleNamespace(policy=ToolPolicy(enabled), confirm=confirm, pause=SimpleNamespace(paused=paused))
    return skill, SkillContext(assistant=SimpleNamespace(brain=brain)), browser


async def say(skill, ctx, text):
    return await skill.run(ctx, skill.match(text))


def test_tool_is_safe_and_found_automatically():
    tool = OpenSiteTool(Web(FakeBrowser()))
    assert tool.tier is Tier.SAFE and tool.name == "open_site"
    assert tool.input_schema["properties"]["site"]["enum"] == [*SITES, "all_reports"]
    assert WebSkill in discover("arvex.skills")
    assert WebSkill.order < AppsSkill.order


def test_table_is_https_only_and_covers_the_spec():
    for key in ["youtube", "google", "github", "github_notifications", "gmail", "wikipedia", "amazon", "reddit",
                "spotify", "maps"]:
        assert key in SITES
    for site in SITES.values():
        assert is_allowed(site.home), site.key
        if site.search:
            assert is_allowed(build_url(site, "x")), site.key


@pytest.mark.parametrize("key,home,search", [
    ("youtube", "https://www.youtube.com/", "https://www.youtube.com/results?search_query=a%20%26b"),
    ("google", "https://www.google.com/", "https://www.google.com/search?q=a%20%26b"),
    ("github", "https://github.com/", "https://github.com/search?q=a%20%26b"),
    ("github_notifications", "https://github.com/notifications", None),
    ("gmail", "https://mail.google.com/", "https://mail.google.com/mail/u/0/#search/a%20%26b"),
    ("wikipedia", "https://en.wikipedia.org/", "https://en.wikipedia.org/w/index.php?search=a%20%26b"),
    ("amazon", "https://www.amazon.com/", "https://www.amazon.com/s?k=a%20%26b"),
    ("reddit", "https://www.reddit.com/", "https://www.reddit.com/search/?q=a%20%26b"),
    ("spotify", "https://open.spotify.com/", "https://open.spotify.com/search/a%20%26b"),
    ("maps", "https://www.google.com/maps", "https://www.google.com/maps/search/a%20%26b"),
])
def test_urls_for_every_site(key, home, search):
    site = SITES[key]
    assert build_url(site, None) == home and build_url(site, "  ") == home
    if search is None:
        with pytest.raises(ValueError):
            build_url(site, "a &b")
    else:
        assert build_url(site, "a &b") == search


def test_query_is_encoded_never_raw():
    site = SITES["youtube"]
    url = build_url(site, "a b&c#d?e/f é")
    assert url == "https://www.youtube.com/results?search_query=a%20b%26c%23d%3Fe%2Ff%20%C3%A9"
    assert build_url(site, "x" * 500).endswith("x" * 200)
    assert "x" * 201 not in build_url(site, "x" * 500)
    evil = build_url(site, "https://evil.example/ javascript:alert(1)")
    assert is_allowed(evil) and "evil.example/" not in evil


def test_is_allowed_rejects_other_addresses():
    for url in ["http://www.youtube.com/", "javascript:alert(1)", "https://evil.example/", "file:///c:/x",
                "https://www.youtube.com.evil.example/", "https://user@evil.example/",
                "https://www.youtube.com@evil.example/", "youtube.com", "", "https://[bad"]:
        assert not is_allowed(url), url
    assert is_allowed("https://www.youtube.com/watch?v=1")


def test_find_site_exact_only():
    assert find_site("YouTube").key == "youtube"
    assert find_site("you tube").key == "youtube"
    assert find_site("my GitHub notifications").key == "github_notifications"
    assert find_site("spotify web").key == "spotify"
    assert find_site("spotify") is None  # the desktop app
    assert find_site("youtub") is None and find_site("youtube.com") is None and find_site("") is None


def test_match_phrases():
    skill = WebSkill()
    for text, want in [
        ("open YouTube", ("youtube", None)),
        ("Hey ARVEX, please open YouTube.", ("youtube", None)),
        ("open my GitHub notifications", ("github_notifications", None)),
        ("open YouTube and search lo-fi", ("youtube", "lo fi")),
        ("open youtube and search for lo fi", ("youtube", "lo fi")),
        ("search YouTube for lo fi beats", ("youtube", "lo fi beats")),
        ("look up black holes on Wikipedia", ("wikipedia", "black holes")),
        ("search for cats on reddit", ("reddit", "cats")),
        ("google best ramen near me", ("google", "best ramen near me")),
        ("open spotify web", ("spotify", None)),
        ("search Spotify for jazz", ("spotify", "jazz")),
        ("open google maps", ("maps", None)),
    ]:
        assert skill.match(text) == (*want, None), text
    assert skill.match("open foo and search bar") == ("", "bar", None)  # unknown site: ours, says so


def test_match_leaves_the_rest_alone():
    skill = WebSkill()
    for text in ["", "open", "open Chrome", "open Spotify", "open the Spotify app", "open the YouTube app",
                 "open YouTube on the other screen", "what is on YouTube", "search my files for budget",
                 "look up the weather on Tuesday", "google", "google maps", "open https://evil.example",
                 "open youtube and search " + "word " * 9, "open it"]:
        assert skill.match(text) is None, text


def test_apps_clash_both_ways(tmp_path):
    win = FakeWin(targets={"Spotify": "C:\\s.exe", "Google Chrome": "C:\\c.exe"}, procs={})
    apps = AppsSkill(win=win, folders=[])
    apps.apps = Apps(make_catalog(tmp_path, ["Spotify", "Google Chrome"], win=win))
    web = WebSkill(browser=FakeBrowser())
    skills = sorted([apps, web], key=lambda s: (s.order, s.name))
    assert find_skill(skills, "open YouTube")[0] is web
    assert find_skill(skills, "open spotify")[0] is apps
    assert find_skill(skills, "open the Spotify app")[0] is apps
    assert find_skill(skills, "open chrome")[0] is apps
    assert find_skill(skills, "open spotify web")[0] is web


async def test_open_and_search_voice():
    skill, ctx, browser = build()
    assert await say(skill, ctx, "open youtube") == "Opening YouTube."
    assert await say(skill, ctx, "open YouTube and search lo-fi") == "Searching YouTube for lo fi."
    assert browser.urls == ["https://www.youtube.com/", "https://www.youtube.com/results?search_query=lo%20fi"]


async def test_unknown_site_opens_nothing():
    skill, ctx, browser = build()
    assert await say(skill, ctx, "open foo and search bar") == "I don't know that site yet."
    result = await OpenSiteTool(skill.web).run({"site": "evil.example", "query": "x"}, ToolContext())
    assert not result.ok and result.text == "I don't know that site yet."
    assert browser.urls == []


async def test_site_without_search_is_refused():
    skill, ctx, browser = build()
    text = await say(skill, ctx, "open github notifications and search bugs")
    assert text == "I can't search GitHub notifications."
    assert browser.urls == []


async def test_off_stays_off_paused_and_no_brain():
    skill, ctx, browser = build(enabled=frozenset({"open_app"}))
    assert "switched off" in await say(skill, ctx, "open youtube")
    assert browser.urls == []
    skill, ctx, browser = build(paused=True)
    assert "paused" in await say(skill, ctx, "open youtube")
    assert browser.urls == []
    skill, _, browser = build()
    assert "can't do that" in await say(skill, SkillContext(), "open youtube")
    assert browser.urls == []


async def test_safe_needs_no_question_but_a_tainted_call_is_asked():
    seen = []

    async def confirm(tool, args, tier):
        seen.append((tool.name, args, tier))
        return False

    skill, ctx, browser = build(confirm=confirm)
    assert await say(skill, ctx, "search youtube for cats") == "Searching YouTube for cats."
    assert seen == []
    policy = ctx.assistant.brain.policy
    assert not await policy.authorize(OpenSiteTool(skill.web), {"site": "google", "query": "x"}, confirm,
                                      tainted=True)
    assert seen[0][0] == "open_site" and seen[0][2] is Tier.CONFIRM
    assert browser.urls == ["https://www.youtube.com/results?search_query=cats"]


async def test_browser_failure_is_reported():
    skill, ctx, browser = build(browser=FakeBrowser(fail=OSError("no default browser")))
    assert await say(skill, ctx, "open youtube") == "I couldn't open YouTube."
    result = await OpenSiteTool(skill.web).run({"site": "youtube"}, ToolContext())
    assert not result.ok


async def test_slow_browser_times_out(monkeypatch):
    monkeypatch.setattr(web_module, "OPEN_TIMEOUT", 0.05)

    class Slow:
        def open(self, url):
            time.sleep(0.3)

    assert await Web(Slow()).open(SITES["youtube"]) == ("I couldn't open YouTube.", False)


async def test_bad_table_entry_fails_safely():
    bad = web_module.Site("x", "X", "http://www.youtube.com/", None)
    browser = FakeBrowser()
    assert await Web(browser).open(bad) == ("I couldn't open X.", False)
    assert browser.urls == []


async def test_tool_runs_and_logs_no_query(caplog):
    browser = FakeBrowser()
    ctx = ToolContext()
    tool = OpenSiteTool(Web(browser))
    with caplog.at_level(logging.INFO):
        ok = await tool.run({"site": "wikipedia", "query": "secret plans"}, ctx)
    assert ok.ok and ok.text == "Searching Wikipedia for secret plans."
    assert browser.urls == ["https://en.wikipedia.org/w/index.php?search=secret%20plans"]
    assert "secret" not in caplog.text and "wikipedia" in caplog.text
    ctx.cancelled.set()
    assert (await tool.run({"site": "google"}, ctx)).text == "Stopped."
    assert len(browser.urls) == 1


def test_describe_has_no_url():
    tool = OpenSiteTool(Web(FakeBrowser()))
    assert tool.describe({"site": "youtube"}) == "open YouTube"
    assert tool.describe({"site": "youtube", "query": "lo-fi"}) == "search YouTube for lo-fi"
    assert tool.describe({"site": "nope"}) is None


def test_off_without_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert WebSkill().setup(SkillContext()) is False
    assert WebSkill(browser=FakeBrowser()).setup(SkillContext()) is True
    assert WebSkill().tools() == []

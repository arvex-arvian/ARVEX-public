"""'Open all reports' (#928): phrase routing, tab order, screen routing, the allow list and the gate. Fake browser."""

import asyncio
import threading
from types import SimpleNamespace

import pytest

from arvex.apps import chrome_window_args
from arvex.monitors import Monitor
from arvex.skills import SkillContext, discover, find_skill
from arvex.skills import web as web_module
from arvex.skills.web import ALL_REPORTS, NO_CHROME, REPORTS, SITES, OpenSiteTool, Site, Web, WebSkill, is_allowed
from arvex.tools import ToolContext
from arvex.tools.policy import ToolPolicy, deny_all

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
URLS = [SITES[k].home for k in REPORTS]
SCREENS = [Monitor(1, 0, 0, 1920, 1080, primary=True), Monitor(2, 1920, 0, 1920, 1080)]


class FakeBrowser:
    def __init__(self, fail_urls=()):
        self.urls, self.started, self.fail_urls = [], [], set(fail_urls)

    def open(self, url):
        if url in self.fail_urls:
            raise OSError("no")
        self.urls.append(url)

    def start(self, args):
        self.started.append(args)


def build(enabled=None, paused=False, confirm=deny_all, chrome=CHROME, fail_urls=()):
    browser = FakeBrowser(fail_urls)
    web = Web(browser, screens=lambda: list(SCREENS), chrome=lambda: chrome, chrome_profile="", tab_gap=0)
    skill = WebSkill(browser=browser, web=web)
    policy = ToolPolicy(enabled)
    asked = []
    original = policy.authorize

    async def counting(*args, **kwargs):
        asked.append(args[1])
        return await original(*args, **kwargs)

    policy.authorize = counting
    brain = SimpleNamespace(policy=policy, confirm=confirm, pause=SimpleNamespace(paused=paused))
    return skill, SkillContext(assistant=SimpleNamespace(brain=brain)), browser, asked


async def say(skill, ctx, text):
    return await skill.run(ctx, skill.match(text))


def test_reports_are_the_five_in_order():
    assert REPORTS == ("office_dashboard", "office_usage", "bug_tracker", "earnings_dashboard", "repo")
    assert URLS == [
        "https://dilshan.example-tailnet.ts.net/office/", "https://claude.ai/artifact/6RNfg32x9PXWhfhaLyoeWJ",
        "https://dilshan.example-tailnet.ts.net/office/bugs/", "https://claude.ai/artifact/Myoi9W1MQhDcqJWvTnK8K6",
        "https://dilshan.example-tailnet.ts.net:8443/arvex/ARVEX/"]
    assert ALL_REPORTS not in SITES


def test_every_site_host_is_on_the_written_out_allow_list():
    from urllib.parse import urlsplit
    assert {urlsplit(s.home).hostname for s in SITES.values()} <= web_module._ALLOWED_HOSTS
    assert "dilshan.example-tailnet.ts.net" in web_module._ALLOWED_HOSTS
    assert not is_allowed("http://dilshan.example-tailnet.ts.net/office/")
    assert not is_allowed("https://dilshan.example-tailnet.ts.net.evil.example/")


@pytest.mark.parametrize("text", ["open all reports", "open all the reports", "show me everything",
                                  "open all dashboards", "all dashboards", "Hey ARVEX, open all reports please."])
def test_phrases_route_to_all_reports(text):
    assert WebSkill().match(text) == (ALL_REPORTS, None, None)


@pytest.mark.parametrize("text,screen", [("open all reports on screen 2", 2),
                                         ("show me everything on display three", 3),
                                         ("all dashboards on monitor nine", 9)])
def test_phrases_with_a_screen(text, screen):
    assert WebSkill().match(text) == (ALL_REPORTS, None, screen)


@pytest.mark.parametrize("text", ["open all reports on screen 10", "show me everything about cats",
                                  "what are all the reports", "open all", "everything", "open everything",
                                  "pull up everything", "everything on screen 2"])
def test_other_phrases_are_not_all_reports(text):
    found = WebSkill().match(text)
    assert found is None or found[0] != ALL_REPORTS


@pytest.mark.parametrize("text,key", [("open the repo", "repo"), ("open the bug tracker", "bug_tracker"),
                                      ("open gitea", "repo"), ("open bugs", "bug_tracker"),
                                      ("open office usage", "office_usage"),
                                      ("open the office dashboard", "office_dashboard")])
def test_single_sites_route_through_the_full_skill_order(text, key):
    skills = []
    for cls in discover("arvex.skills"):
        try:
            skills.append(cls())
        except TypeError:
            continue
    skills.sort(key=lambda s: (s.order, s.name))
    found = find_skill(skills, text)
    assert found is not None and found[0].name == "web", text
    assert found[0].match(text)[0] == key


async def test_no_screen_opens_five_tabs_in_order_after_one_question():
    skill, ctx, browser, asked = build()
    assert await say(skill, ctx, "open all reports") == "Opening all five reports."
    assert browser.urls == URLS and browser.started == []
    assert len(asked) == 1


async def test_screen_opens_one_chrome_window_with_all_tabs():
    skill, ctx, browser, asked = build()
    assert await say(skill, ctx, "show me everything on screen 2") == "Opening all five reports on screen 2."
    assert browser.urls == []
    assert browser.started == [chrome_window_args(CHROME, (1920, 0, 1920, 1080), URLS)]
    assert browser.started[0][-5:] == URLS and len(asked) == 1


async def test_missing_screen_opens_nothing():
    skill, ctx, browser, _ = build()
    assert await say(skill, ctx, "open all reports on screen 5") == "I only see screens 1 to 2."
    assert browser.urls == browser.started == []


async def test_no_chrome_falls_back_to_tabs_and_says_so():
    skill, ctx, browser, _ = build(chrome=None)
    assert await say(skill, ctx, "open all reports on screen 1") == NO_CHROME
    assert browser.urls == URLS and browser.started == []


async def test_no_chrome_fallback_with_a_failing_tab_names_it():
    skill, ctx, browser, _ = build(chrome=None, fail_urls=[SITES["repo"].home])
    assert await say(skill, ctx, "open all reports on screen 1") == "I opened 4 of 5; the repo didn't open."
    assert browser.urls == URLS[:4] and browser.started == []


async def test_a_hung_browser_times_out_says_what_opened_and_stops_the_rest(monkeypatch):
    skill, ctx, browser, _ = build()
    release = threading.Event()
    real_open = browser.open

    def hang_on_third(url):
        if url == URLS[2]:
            release.wait(10)
        real_open(url)
    browser.open = hang_on_third
    monkeypatch.setattr(web_module, "OPEN_TIMEOUT", 0.0)  # only the per-tab slack is left as the wait
    assert await say(skill, ctx, "open all reports") == (
        "I opened 2 of 5; the bug tracker and the earnings dashboard and the repo didn't open.")
    release.set()
    for _ in range(200):  # let the thread finish the hung tab, then see that it stopped
        if len(browser.urls) == 3:
            break
        await asyncio.sleep(0.01)
    await asyncio.sleep(0.05)
    assert browser.urls == URLS[:3]


async def test_a_cancelled_turn_opens_no_more_tabs():
    browser = FakeBrowser()
    web = Web(browser, tab_gap=5.0)  # a long gap, so the cancel lands while the thread waits for the next tab
    first, finished = threading.Event(), threading.Event()
    real_open, real_many = browser.open, web._open_many

    def open_and_flag(url):
        real_open(url)
        first.set()

    def tracked(*args):
        try:
            return real_many(*args)
        finally:
            finished.set()
    browser.open, web._open_many = open_and_flag, tracked
    task = asyncio.create_task(web.open_many([SITES[k] for k in REPORTS]))
    assert await asyncio.to_thread(first.wait, 2)
    task.cancel()  # "stop", Esc or a new trigger cuts the turn short
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await asyncio.to_thread(finished.wait, 2)  # the thread ends at once, not after the gap
    assert browser.urls == URLS[:1]


async def test_a_report_on_a_host_not_allowed_refuses_everything(monkeypatch):
    skill, ctx, browser, _ = build()
    monkeypatch.setitem(SITES, "repo", Site("repo", "the repo", "https://evil.example/", None))
    assert await say(skill, ctx, "open all reports") == "I couldn't open the reports."
    assert await say(skill, ctx, "open all reports on screen 1") == "I couldn't open the reports."
    assert browser.urls == browser.started == []


async def test_partial_failure_names_what_did_not_open():
    skill, ctx, browser, _ = build(fail_urls=[SITES["repo"].home])
    assert await say(skill, ctx, "open all reports") == "I opened 4 of 5; the repo didn't open."
    assert browser.urls == URLS[:4]


async def test_two_failures_are_joined_with_and():
    skill, ctx, _, _ = build(fail_urls=[URLS[1], URLS[4]])
    assert await say(skill, ctx, "all dashboards") == (
        "I opened 3 of 5; the office usage dashboard and the repo didn't open.")


async def test_everything_failing_says_so():
    skill, ctx, _, _ = build(fail_urls=URLS)
    assert await say(skill, ctx, "all dashboards") == "I couldn't open the reports."


async def test_chrome_failing_to_start_is_reported():
    skill, ctx, browser, _ = build()

    def boom(args):
        raise OSError("denied")
    browser.start = boom
    assert await say(skill, ctx, "open all reports on screen 1") == "I couldn't open the reports."


async def test_paused_off_or_declined_opens_nothing():
    for kwargs, said in [({"paused": True}, "My tools are paused, so I've left it alone."),
                         ({"enabled": frozenset({"open_app"})}, "Opening websites is switched off."),
                         ({}, None)]:
        skill, ctx, browser, _ = build(**kwargs)
        if said is None:  # declined: a confirmer that says no, with the tool above SAFE
            ctx.assistant.brain.policy.authorize = lambda *a, **k: _no()
            said = "Understood. I haven't opened the reports."
        assert await say(skill, ctx, "open all reports") == said
        assert browser.urls == browser.started == []


async def _no():
    return False


def test_tool_enum_and_description():
    tool = OpenSiteTool(None)
    assert tool.input_schema["properties"]["site"]["enum"][-1] == ALL_REPORTS
    assert tool.describe({"site": ALL_REPORTS}) == "open all five reports"
    assert tool.describe({"site": ALL_REPORTS, "screen": 2}) == "open all five reports on screen 2"


async def test_claude_path_opens_all_reports_and_refuses_a_search():
    _, _, browser, _ = build()
    tool = OpenSiteTool(Web(browser, screens=lambda: list(SCREENS), chrome=lambda: CHROME, tab_gap=0))
    ctx = ToolContext()
    result = await tool.run({"site": ALL_REPORTS}, ctx)
    assert result.ok and browser.urls == URLS
    result = await tool.run({"site": ALL_REPORTS, "query": "cats"}, ctx)
    assert not result.ok and result.text == "I can't search the reports." and browser.urls == URLS
    result = await tool.run({"site": ALL_REPORTS, "screen": "x"}, ctx)
    assert not result.ok and browser.urls == URLS


def test_chrome_window_args_takes_a_list_and_refuses_one_bad_address():
    box = (0, 0, 10, 10)
    assert chrome_window_args(CHROME, box, ["https://a.example/", "https://b.example/"])[-2:] == [
        "https://a.example/", "https://b.example/"]
    with pytest.raises(ValueError):
        chrome_window_args(CHROME, box, ["https://a.example/", "--evil"])
    with pytest.raises(ValueError):
        chrome_window_args(CHROME, box, [])

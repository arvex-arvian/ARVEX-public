"""The office and earnings dashboards, and "open X on screen N" (#947). No real browser, no real monitors."""

import sys
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest

from arvex.apps import find_chrome
from arvex.monitors import Monitor
from arvex.skills import SkillContext, discover, find_skill
from arvex.skills import web as web_module
from arvex.skills.web import NO_CHROME, SITES, OpenSiteTool, Web, WebSkill, is_allowed
from arvex.tools import Tier, ToolContext
from arvex.tools.policy import ToolPolicy, deny_all

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
OFFICE = "https://dilshan.example-tailnet.ts.net/office/"
EARNINGS = "https://claude.ai/artifact/Myoi9W1MQhDcqJWvTnK8K6"
HOMES = {s.home for s in SITES.values()}

# Dilshan's PC: 1 far left, 2 top middle, 3 bottom middle (main), 4 portrait on the right.
DILSHAN = [
    Monitor(1, -1920, 540, 1920, 1080),
    Monitor(2, 0, 0, 1920, 1080),
    Monitor(3, 0, 1080, 1920, 1080, primary=True),
    Monitor(4, 1920, 200, 1080, 1920),
]


class FakeBrowser:
    def __init__(self, fail=None):
        self.urls = []
        self.started = []
        self.fail = fail

    def open(self, url):
        self.urls.append(url)

    def start(self, args):
        if self.fail:
            raise self.fail
        self.started.append(args)


def build(monitors=DILSHAN, chrome=CHROME, enabled=None, fail=None):
    browser = FakeBrowser(fail)
    web = Web(browser, screens=lambda: list(monitors), chrome=lambda: chrome, chrome_profile="Profile 3")
    skill = WebSkill(browser=browser, web=web)
    brain = SimpleNamespace(policy=ToolPolicy(enabled), confirm=deny_all, pause=SimpleNamespace(paused=False))
    return skill, SkillContext(assistant=SimpleNamespace(brain=brain)), browser


async def say(skill, ctx, text):
    return await skill.run(ctx, skill.match(text))


def test_dashboards_are_in_the_table_and_cannot_be_searched():
    office, earnings = SITES["office_dashboard"], SITES["earnings_dashboard"]
    assert (office.name, office.home, office.search) == ("the office dashboard", OFFICE, None)
    assert office.aliases == ("dashboard", "office dashboard")
    assert (earnings.name, earnings.home, earnings.search) == ("the earnings dashboard", EARNINGS, None)
    assert earnings.aliases == ("earnings", "earnings dashboard", "money dashboard")
    assert is_allowed(OFFICE) and is_allowed(EARNINGS)
    assert {urlsplit(s.home).hostname for s in SITES.values()} <= web_module._ALLOWED_HOSTS
    assert not is_allowed("https://evil.github.io/") and not is_allowed("https://claude.ai.evil.example/")


@pytest.mark.parametrize("text,want", [
    ("open the dashboard on screen 1", ("office_dashboard", None, 1)),
    ("open the dashboard", ("office_dashboard", None, None)),
    ("Hey ARVEX, open the office dashboard on display 2, please.", ("office_dashboard", None, 2)),
    ("open the office dashboard", ("office_dashboard", None, None)),
    ("open the office dashboard on monitor three", ("office_dashboard", None, 3)),
    ("open the earnings dashboard on display 4", ("earnings_dashboard", None, 4)),
    ("pull up earnings on screen four", ("earnings_dashboard", None, 4)),
    ("open the money dashboard on monitor nine", ("earnings_dashboard", None, 9)),
    ("open YouTube on screen 2", ("youtube", None, 2)),
    ("search YouTube for lo fi on screen two", ("youtube", "lo fi", 2)),
])
def test_match_dashboards_and_screens(text, want):
    assert WebSkill().match(text) == want


@pytest.mark.parametrize("text", [
    "what's on the dashboard?", "open YouTube on the TV", "open the dashboard app", "open dashboard on screen",
    "open dashboard on screen 10", "open dashboard on screen 0", "open dashboard on screen zero",
    "open office",  # Microsoft or LibreOffice: the apps skill
])
def test_match_leaves_these_alone(text):
    assert WebSkill().match(text) is None


def test_no_other_skill_takes_these_first():
    skills = []
    for cls in discover("arvex.skills"):
        try:
            skills.append(cls())
        except TypeError:  # needs arguments; such skills aren't reachable without setup either
            continue
    skills.sort(key=lambda s: (s.order, s.name))
    # "open the office" is ARVEX HQ now (arvex/skills/hq.py), "open the office dashboard" stays here
    for text in ["open the dashboard on screen 1", "open the earnings dashboard on display 4",
                 "open the office dashboard"]:
        found = find_skill(skills, text)
        assert found is not None and found[0].name == "web", text


async def test_screen_1_opens_a_maximised_chrome_window_there():
    skill, ctx, browser = build()
    assert await say(skill, ctx, "open the dashboard on screen 1") == "Opening the office dashboard on screen 1."
    assert browser.started == [[CHROME, "--profile-directory=Profile 3", "--new-window",
                                "--window-position=-1920,540", "--window-size=1920,1080", "--start-maximized",
                                OFFICE]]
    assert browser.urls == []


async def test_screen_4_is_the_portrait_one():
    skill, ctx, browser = build()
    text = await say(skill, ctx, "open the earnings dashboard on display four")
    assert text == "Opening the earnings dashboard on screen 4."
    assert browser.started[0][-4:] == ["--window-position=1920,200", "--window-size=1080,1920",
                                       "--start-maximized", EARNINGS]


async def test_no_screen_opens_it_the_usual_way():
    skill, ctx, browser = build()
    assert await say(skill, ctx, "open the dashboard") == "Opening the office dashboard."
    assert browser.urls == [OFFICE] and browser.started == []


async def test_missing_screen_opens_nothing():
    skill, ctx, browser = build()
    assert await say(skill, ctx, "open the dashboard on screen 5") == "I only see screens 1 to 4."
    skill, ctx, empty = build(monitors=[])
    assert await say(skill, ctx, "open the dashboard on screen 1") == "I can't see your screens from here."
    assert browser.urls == browser.started == empty.urls == empty.started == []


async def test_no_chrome_falls_back_to_the_usual_browser():
    skill, ctx, browser = build(chrome=None)
    assert await say(skill, ctx, "open the dashboard on screen 2") == NO_CHROME
    assert browser.urls == [OFFICE] and browser.started == []


async def test_chrome_failing_to_start_is_reported():
    skill, ctx, browser = build(fail=OSError("access denied"))
    assert await say(skill, ctx, "open the dashboard on screen 2") == "I couldn't open the office dashboard."


async def test_switched_off_stays_off_with_a_screen():
    skill, ctx, browser = build(enabled=frozenset({"open_app"}))
    assert "switched off" in await say(skill, ctx, "open the dashboard on screen 1")
    assert browser.urls == browser.started == []


def test_plain_open_the_office_is_not_the_web_skills():
    skill, _ctx, _browser = build()
    assert skill.match("open the office") is None  # it is ARVEX HQ (arvex/skills/hq.py)


async def test_every_address_comes_from_the_table():
    skill, ctx, browser = build()
    for text in ["open the dashboard on screen 1", "open earnings on screen 4", "open the office dashboard",
                 "open the dashboard and search secret plans on screen 1", "open earnings and search evil.example"]:
        await say(skill, ctx, text)
    opened = browser.urls + [args[-1] for args in browser.started]
    assert opened == [OFFICE, OFFICE, EARNINGS]
    assert not any("secret" in " ".join(args) or "evil" in " ".join(args) for args in browser.started)
    assert set(opened) <= HOMES
    assert await say(skill, ctx, "open the dashboard and search secret") == "I can't search the office dashboard."


def test_tool_has_an_optional_screen_and_stays_safe():
    tool = OpenSiteTool(Web(FakeBrowser()))
    assert tool.tier is Tier.SAFE
    assert tool.input_schema["properties"]["screen"]["type"] == "integer"
    assert tool.input_schema["required"] == ["site"]
    assert tool.describe({"site": "office_dashboard", "screen": 4}) == "open the office dashboard on screen 4"
    assert tool.describe({"site": "office_dashboard", "screen": "x"}) == "open the office dashboard"


async def test_tool_opens_on_a_screen_and_refuses_a_bad_one():
    skill, _, browser = build()
    tool = OpenSiteTool(skill.web)
    result = await tool.run({"site": "earnings_dashboard", "screen": 4}, ToolContext())
    assert result.ok and result.text == "Opening the earnings dashboard on screen 4."
    assert browser.started[0][-1] == EARNINGS
    missing = await tool.run({"site": "office_dashboard", "screen": 7}, ToolContext())
    assert not missing.ok and missing.text == "I only see screens 1 to 4."
    for bad in ["two", True, 1.5, [1]]:
        refused = await tool.run({"site": "office_dashboard", "screen": bad}, ToolContext())
        assert not refused.ok, bad
    assert len(browser.started) == 1 and browser.urls == []
    plain = await tool.run({"site": "office_dashboard"}, ToolContext())
    assert plain.ok and browser.urls == [OFFICE]


async def test_tool_goes_through_the_same_gate():
    skill, ctx, browser = build()
    policy = ctx.assistant.brain.policy
    args = {"site": "office_dashboard", "screen": 1}
    assert await policy.authorize(OpenSiteTool(skill.web), args, deny_all)
    off = ToolPolicy(frozenset({"open_app"}))
    assert not await off.authorize(OpenSiteTool(skill.web), args, deny_all)


def test_setup_numbers_screens_like_windows_settings(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(web_module, "list_monitors", lambda: [Monitor(1, 0, 0, 1920, 1080, primary=True),
                                                              Monitor(2, 1920, 0, 1920, 1080)])
    monkeypatch.setenv("ARVEX_CHROME_PROFILE", "Profile 3")
    skill = WebSkill()
    assert skill.setup(SkillContext(settings=SimpleNamespace(screen_numbers="2,1")))
    first = skill.web.screens()[0]
    assert (first.number, first.x) == (1, 1920)  # Settings' screen 1 is DISPLAY2
    assert skill.web.chrome_profile == "Profile 3"


def test_find_chrome_looks_in_the_usual_folders(tmp_path):
    def install(base):
        exe = tmp_path / base / "Google" / "Chrome" / "Application" / "chrome.exe"
        exe.parent.mkdir(parents=True)
        exe.write_text("")
        return str(exe)

    env = {"ProgramFiles": str(tmp_path / "pf"), "ProgramFiles(x86)": str(tmp_path / "pf86"),
           "LOCALAPPDATA": str(tmp_path / "local")}
    assert find_chrome(env) is None
    assert find_chrome({}) is None
    local = install("local")
    assert find_chrome(env) == local
    pf = install("pf")
    assert find_chrome(env) == pf  # all users first

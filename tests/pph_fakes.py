"""A fake PeoplePerHour offer form for the PPH offer skill's tests (#1077): no Chrome, no network."""

from __future__ import annotations

import asyncio
import datetime as dt
from types import SimpleNamespace

from arvex.browser import BrowserPool, BrowserSite
from arvex.skills import SkillContext
from arvex.skills.browser import BrowserSkill
from arvex.skills.pph_offers import PphOffersSkill
from arvex.tools.policy import ToolPolicy, deny_all

from .browser_fakes import FakePage, make_session

TODAY = dt.date(2026, 12, 3)
PPH = BrowserSite("pph", "People Per Hour", "https://www.peopleperhour.com/")
GITHUB = BrowserSite("github", "GitHub", "https://github.com/")

RISKY = [{"name": "Publish"}, {"name": "Submit"}, {"name": "Upload cover"}, {"name": "Save and continue"}]
STEP_ONE = dict(fields=[{"label": "Offer title", "kind": "text"}, {"label": "Description", "kind": "textarea"}],
                buttons=[*RISKY, {"name": "Next"}])
STEP_TWO = dict(fields=[{"label": "Price", "kind": "text"}, {"label": "Delivery time", "kind": "text"}],
                buttons=[{"name": "Back"}, *RISKY])


class StepPage(FakePage):
    """A form over several pages: pressing "Next" shows the next one. Remembers every button pressed."""

    def __init__(self, *steps: dict) -> None:
        super().__init__(**steps[0])
        self.steps = list(steps)
        self.step = 0
        self.pressed: list[str] = []
        self.typed: dict[str, str] = {}  # field label -> value, across the steps
        self.typing = asyncio.Event()  # set by the first field typed in, so tests wait on a sign, not a time
        self.clicking = asyncio.Event()  # set when a button press starts
        self.click_delay = 0.0

    def locator(self, selector):
        loc = super().locator(selector)
        click, page = loc.click, self

        async def press(timeout=None):
            index = int(loc.ref) - len(page.fields) - 1
            name = page.buttons[index]["name"]
            page.pressed.append(name)
            page.clicking.set()
            if page.click_delay:
                await asyncio.sleep(page.click_delay)
            await click(timeout)
            if name == "Next" and page.step + 1 < len(page.steps):
                page.step += 1
                page.fields = [dict(f) for f in page.steps[page.step]["fields"]]
                page.buttons = [dict(b) for b in page.steps[page.step]["buttons"]]
                page.url = f"https://www.peopleperhour.com/offer/new?step={page.step + 1}"

        async def type_in(value, timeout=None):
            page.typing.set()
            page.typed[page.fields[int(loc.ref) - 1]["label"]] = value
            await fill(value, timeout)

        fill = loc.fill
        loc.click, loc.fill = press, type_in
        return loc


def build(tmp_path, page: FakePage | None = None, sites=(PPH, GITHUB), skills=True, paused=False):
    """The skill, its context, the pool, the page and the lines the pool said."""
    page = page if page is not None else StepPage(STEP_ONE, STEP_TWO)
    primary, _ = make_session(page, {s.key: s for s in sites})
    said: list[str] = []

    async def say(line):
        said.append(line)
        return True

    pool = BrowserPool(primary.sites, None, primary=primary, say=say)
    browser = BrowserSkill(primary, pool)
    brain = SimpleNamespace(policy=ToolPolicy(), confirm=deny_all, pause=SimpleNamespace(paused=paused))
    ctx = SkillContext(assistant=SimpleNamespace(brain=brain, jobs=None, skills=[browser] if skills else []))
    skill = PphOffersSkill(progress_file=tmp_path / "pph" / "progress.json", today=lambda: TODAY)
    return skill, ctx, pool, page, said


async def ask(skill, ctx, text):
    request = skill.match(text)
    assert request is not None, text
    result = await skill.run(ctx, request)
    return result if isinstance(result, str) else "".join([p async for p in result])

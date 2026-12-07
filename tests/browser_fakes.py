"""A fake page for ARVEX's browser (#893): no Chrome, no Playwright, no network."""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

from arvex.browser.session import READ_JS, BrowserSession, BrowserSite


class FakeLocator:
    def __init__(self, page, ref):
        self.page = page
        self.ref = ref

    async def fill(self, value, timeout=None):
        if self.page.fill_delay:
            await asyncio.sleep(self.page.fill_delay)
        self.page.actions.append(("fill", self.ref, value))
        if self.page.fill_moves_to:
            self.page.url = self.page.fill_moves_to

    async def select_option(self, label=None, timeout=None):
        self.page.actions.append(("select", self.ref, label))

    async def click(self, timeout=None):
        self.page.actions.append(("click", self.ref))
        if self.page.click_moves_to:
            self.page.url = self.page.click_moves_to
        if self.page.click_popup:
            self.page.context.pages.append(object())


class FakePage:
    def __init__(self, fields=(), buttons=(), text="Hello", frames=(), url="about:blank"):
        self.url = url
        self.fields = [dict(f) for f in fields]
        self.buttons = [dict(b) for b in buttons]
        self.text = text
        self.frames = list(frames)
        self.actions: list[tuple] = []
        self.scripts: list[str] = []
        self.init_scripts: list[str] = []
        self.closed = False
        self.redirect: str | None = None
        self.goto_error: Exception | None = None
        self.fill_delay = 0.0
        self.fill_moves_to: str | None = None
        self.click_moves_to: str | None = None
        self.click_popup = False
        self.context = SimpleNamespace(pages=[self])

    async def goto(self, url, **kwargs):
        if self.goto_error is not None:
            raise self.goto_error
        self.actions.append(("goto", url))
        self.url = self.redirect or url

    async def add_init_script(self, script):
        self.init_scripts.append(script)

    async def evaluate(self, script):
        self.scripts.append(script)
        if script == READ_JS:
            fields = [{"ref": str(i + 1), **f} for i, f in enumerate(self.fields)]
            buttons = [{"ref": str(len(fields) + i + 1), **b} for i, b in enumerate(self.buttons)]
            return {"text": self.text, "fields": fields, "buttons": buttons, "frames": self.frames}
        return None

    def locator(self, selector):
        ref = re.fullmatch(r'\[data-arvex-ref="(\d+)"\]', selector).group(1)
        return FakeLocator(self, ref)

    async def screenshot(self, **kwargs):
        self.actions.append(("screenshot", kwargs.get("type")))
        return b"\xff\xd8jpeg"

    def is_closed(self):
        return self.closed

    def ref_of(self, label: str) -> str:
        """The ref the fake gives the field or button called `label`."""
        for i, f in enumerate(self.fields):
            if f.get("label") == label:
                return str(i + 1)
        for i, b in enumerate(self.buttons):
            if b.get("name") == label:
                return str(len(self.fields) + i + 1)
        raise KeyError(label)


SITES = {s.key: s for s in (BrowserSite("upwork", "Upwork", "https://www.upwork.com/"),
                            BrowserSite("github", "GitHub", "https://github.com/"))}

UPWORK_FORM = dict(
    fields=[{"label": "Title", "kind": "text"}, {"label": "Hourly rate", "kind": "text"},
            {"label": "Password", "kind": "password"}, {"label": "Country", "kind": "select",
                                                         "options": ["Australia", "Sri Lanka"]},
            {"label": "I agree to the terms", "kind": "checkbox"}],
    buttons=[{"name": "Save draft"}, {"name": "Submit proposal"}, {"name": "Continue"}, {"name": "Show more"}],
)


def make_session(page: FakePage | None = None, sites=None) -> tuple[BrowserSession, FakePage]:
    page = page or FakePage(**UPWORK_FORM)
    connects = []

    async def connect():
        connects.append(1)
        return page.context, page

    session = BrowserSession(sites or SITES, connect)
    session.connects = connects  # type: ignore[attr-defined]
    return session, page


class FakeConnector:
    """Opens FakePages as extra windows (#1035): remembers where and under what label each one was opened."""

    def __init__(self, **form):
        self.form = form or UPWORK_FORM
        self.opened: list[tuple[tuple[int, int] | None, str, FakePage]] = []

    async def new_window(self, position, label):
        page = FakePage(**self.form)
        self.opened.append((position, label, page))
        return page.context, page


FOUR_SITES = {s.key: s for s in (BrowserSite("upwork", "Upwork", "https://www.upwork.com/"),
                                 BrowserSite("fiverr", "Fiverr", "https://www.fiverr.com/"),
                                 BrowserSite("github", "GitHub", "https://github.com/"),
                                 BrowserSite("gumroad", "Gumroad", "https://gumroad.com/"))}


def make_pool(sites=None, screens=(), face=None, say=None, start_job=None, connector=True):
    """A pool whose first window is a FakePage session and whose other windows come from a FakeConnector."""
    from arvex.browser.pool import BrowserPool

    primary, page = make_session(sites=sites or FOUR_SITES)
    fake = FakeConnector() if connector else None
    spots = {n: (n * 1000, 0) for n in range(1, 10)}
    pool = BrowserPool(primary.sites, fake, spot=spots.get, primary=primary, screens=lambda: list(screens),
                       face=lambda: face, say=say, start_job=start_job)
    return pool, page, fake

"""`BrowserSession`: one page in ARVEX's own Chrome, and the actions on it (#893).

Only `locator.fill`, `select_option` and `click` act on the page: no key presses, no mouse, no focus
changes. Every action first reads the page again, so the sensitive-field and risky-button checks are
made on the element actually there, not on what Claude asked for. Moved out of `session.py` (#1736);
attaching, the site guard, abort and close are in `session_base.py`.
"""

from __future__ import annotations

import asyncio

from .fields import Button, Field, FillReport, find_button, find_by_label, is_captcha_frame
from .page import BrowserUnavailable, PageState, _ref
from .session_base import SessionBase
from .session_lines import OFF_LIST, POPUP, READ_JS, SLOW


class BrowserSession(SessionBase):
    """One tab in ARVEX's Chrome. `connect()` returns (context, page) and is the only way in."""

    async def open(self, key: str) -> str:
        """Open an allowed site's home page. Returns the line to say."""
        site = self.sites.get(key)
        if site is None:
            raise BrowserUnavailable("I don't know that site yet.")
        page = await self._page()
        self._abort = False
        try:
            await page.goto(site.home, wait_until="domcontentloaded", timeout=self.nav_timeout_ms)
        except Exception as exc:
            if type(exc).__name__ == "TimeoutError" or isinstance(exc, asyncio.TimeoutError):
                self.site, self.off_list = site, False
                return SLOW.format(site=site.name)
            raise
        self.site, self.off_list = site, False
        if not site.owns(page.url):  # a redirect off the list
            self.off_list = True
            return OFF_LIST
        return f"{site.name} is open in my browser."

    async def read(self) -> PageState:
        page = await self._page()
        self._guard(page)
        raw = await page.evaluate(READ_JS)
        raw = raw if isinstance(raw, dict) else {}
        fields = [Field(**{k: v for k, v in f.items() if k in Field.__dataclass_fields__})
                  for f in raw.get("fields", []) if isinstance(f, dict) and "ref" in f]
        buttons = [Button(str(b.get("ref")), str(b.get("name", ""))) for b in raw.get("buttons", [])
                   if isinstance(b, dict) and "ref" in b]
        frames = [str(f) for f in raw.get("frames", [])]
        return PageState(str(raw.get("text", "") or ""), fields, buttons, any(is_captcha_frame(f) for f in frames))

    async def fill(self, items: list[tuple[str, str]]) -> FillReport:
        """Fill fields by label, one batch per form. Sensitive fields and tick boxes are skipped."""
        state = await self.read()
        page = self.page
        assert page is not None
        before = page.url
        report = FillReport(total=len(items), captcha=state.captcha)  # the CAPTCHA frame itself is never touched
        self._abort = False
        self.busy, self.progress, self.interrupted = True, (0, len(items)), None
        try:
            for label, value in items:
                if self._abort:
                    report.stopped = True
                    break
                found = find_by_label(state.fields, label)
                if found is None:
                    report.not_found.append(" ".join(str(label).split())[:60])
                    continue
                why = found.sensitive
                if why is None and found.kind in ("checkbox", "radio"):
                    why = "tick box"  # agreeing to terms and choosing options stay Dilshan's
                if why is not None:
                    report.skipped.append((found.title, why))
                    continue
                target = page.locator(_ref(found.ref))
                if found.kind == "select":
                    await target.select_option(label=str(value), timeout=self.action_timeout_ms)
                else:
                    await target.fill(str(value), timeout=self.action_timeout_ms)
                report.filled.append(found.title)
                self.progress = (len(report.filled), len(items))
        except asyncio.CancelledError:
            self.interrupted = self.progress
            raise
        finally:
            self.busy = False
        report.url_changed = page.url != before
        return report

    async def select(self, label: str, option: str) -> bool:
        state = await self.read()
        found = find_by_label(state.fields, label)
        if found is None or found.kind != "select" or found.sensitive:
            return False
        assert self.page is not None
        await self.page.locator(_ref(found.ref)).select_option(label=option, timeout=self.action_timeout_ms)
        return True

    async def resolve_button(self, name: str) -> str | None:
        """The real name of the button `name` finds on the page now, or None."""
        state = await self.read()
        found = find_button(state.buttons, name)
        return found.name if found is not None else None

    async def click(self, resolved_name: str) -> str:
        """Click the button with this exact resolved name. Returns the line to say afterwards."""
        state = await self.read()
        found = next((b for b in state.buttons if b.name == resolved_name), None)
        if found is None:
            return f"I can't find a button called {resolved_name} on this page."
        page = self.page
        assert page is not None
        pages_before = len(getattr(self.context, "pages", []) or [])
        await page.locator(_ref(found.ref)).click(timeout=self.action_timeout_ms)
        line = f"I've pressed {found.name}."
        if len(getattr(self.context, "pages", []) or []) > pages_before:
            line += " " + POPUP
        if self.site is not None and not self.site.owns(page.url):
            self.off_list = True
            line += " " + OFF_LIST
        return line

    async def screenshot(self) -> bytes:
        page = await self._page()
        self._guard(page)
        shot = await page.screenshot(type="jpeg", quality=70, timeout=self.action_timeout_ms)
        self.last_shot = bytes(shot)
        return self.last_shot

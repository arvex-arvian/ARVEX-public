"""The shop skill's make job, savings tab and Claude draft call, moved out of `shop.py` (#1745)."""

from __future__ import annotations

import asyncio

from .. import workbrain
from ..shop import listing as lst
from ..shop.ideas import BUDGET_ID, Idea
from ..usage import WORK
from ..usage import ledger as usage_ledger
from ..vault.redact import REDACTOR
from . import SkillContext
from .shop_phrases import (
    LISTING_MAX_TOKENS,
    NOT_MADE,
    SAVINGS_FAILED,
    SAVINGS_WAIT,
    log,
)


class MakeMixin:
    """Making a product, the savings tab and the brain's draft call, mixed into ShopSkill (#1745)."""

    async def _make(self, ctx: SkillContext, idea: Idea, label: str) -> None:
        """The job: build in a thread, then say how it went. A failure is announced too."""
        try:
            await asyncio.to_thread(self._build, idea)
            report = self.store.read_check(idea.id)
            if report.get("ok"):
                said = f"The {label} is ready. All checks passed."
            else:
                failed = next((c.get("name", "") for c in report.get("checks", []) if not c.get("ok")), "")
                said = f"The {label} failed its checks: {failed.replace('_', ' ') or 'unknown'}."
        except Exception:
            log.warning("Making the %s failed", label, exc_info=True)
            said = f"I couldn't make the {label}."
        if ctx.notifier is not None:
            await ctx.notifier.notify(said)

    def _brain_generate(self, ctx: SkillContext, max_tokens: int = LISTING_MAX_TOKENS, what: str = "Listing",
                        api_timeout: float = lst.DRAFT_TIMEOUT) -> lst.Generate | None:
        """The work brain on the Max plan first (#965), then one Claude API call with the given text only: no chat
        history, no memory, no tools. The API leg keeps its own `api_timeout`."""
        brain = getattr(ctx.assistant, "brain", None)
        client = getattr(brain, "client", None)
        work = workbrain.current()
        if client is None and work is None:
            return None

        async def api(system: str, user: str) -> str:
            if client is None:
                raise workbrain.WorkBrainUnavailable("no client")
            response = await client.beta.messages.create(
                model=brain.model, max_tokens=max_tokens, system=system,
                messages=[{"role": "user", "content": REDACTOR.scrub(user)}])
            usage = getattr(response, "usage", None)
            usage_ledger.record_api_usage_soon(brain.model, usage, WORK)  # never waits on the disk
            log.info("%s draft tokens: in %s, out %s", what, getattr(usage, "input_tokens", "?"),
                     getattr(usage, "output_tokens", "?"))
            return "".join(b.text for b in response.content if getattr(b, "type", "") == "text")

        async def generate(system: str, user: str) -> str:
            if work is not None:
                text = await work.try_max(user, system=system)  # records its own max/work line
                if text is not None:
                    return text
            return await asyncio.wait_for(api(system, user), api_timeout)

        return generate

    def _draft_timeout(self, api_timeout: float) -> float:
        """How long a background draft may take: long enough for a Max run when Max is on, else as before."""
        work = workbrain.current()
        if self.generate is None and work is not None and work.max_on():
            return workbrain.LOCK_WAIT + workbrain.TIMEOUT + api_timeout
        return api_timeout

    def _build(self, idea: Idea) -> None:
        from ..shop.product import make_product  # loads openpyxl and python-docx only when needed

        make_product(idea, self.store)

    async def _savings(self) -> str:
        folder = self.store.files_dir(BUDGET_ID)
        status = self.store.read_state(BUDGET_ID).get("status")
        if status is None or not any(folder.glob("*.xlsx")):
            return NOT_MADE
        if status == "making":
            return SAVINGS_WAIT
        try:
            report = await asyncio.to_thread(self._add_savings)
        except Exception:
            log.warning("Adding the savings sheet failed", exc_info=True)
            return SAVINGS_FAILED
        if report.ok:
            return "Done. The budget planner has a savings tab now, and it passed its checks."
        return f"I added the savings tab, but it failed a check: {report.first_failure.replace('_', ' ')}."

    def _add_savings(self):
        from ..shop.product import add_savings_sheet

        return add_savings_sheet(self.store)

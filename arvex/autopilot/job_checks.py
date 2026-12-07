"""The autopilot's read-only checks (#974): the post check, publish check, niche scan and Apify check.

Moved out of `jobs.py` (#1735). `datetime` is read from `jobs` when a job runs, where tests patch it.
"""

from __future__ import annotations

import asyncio
import logging

from .. import workbrain
from ..publish import check as publish_check
from ..publish import fetch as publish_fetch
from ..publish import runsheet as publish_runsheet
from ..shop.apify import NoEarningsApi
from ..shop.apify import NotConnected as ApifyNotConnected
from ..youtube import crosspost, postcheck
from . import jobs as _jobs
from . import niche
from .job_base import AdapterBase, _guard, niche_folder
from .routine import NotBuiltYet

log = logging.getLogger(__name__)


class CheckJobs(AdapterBase):
    async def post_check(self) -> str:
        return await _guard("post_check", self._post_check)

    async def _post_check(self) -> str:
        """Read-only (#1101). Pushes once per failed Short, and once a day when the sign-in has expired."""
        ctx = self._ctx()
        upload = self._skill(ctx, "youtube_upload", "the post check")
        client = self.live_videos or postcheck.make_client()
        if client is None:
            raise NotBuiltYet("YouTube isn't connected")
        now = _jobs.datetime.now().astimezone()
        results = await postcheck.check_due(upload.root, client, now)
        try:
            await asyncio.to_thread(crosspost.write_for, upload.root, results)  # the Reel/TikTok packs (#1122)
        except Exception as exc:  # an optional extra: the post check still reports
            log.warning("cross-post packs failed this run (%s)", type(exc).__name__)
        notifier = getattr(ctx, "notifier", None)
        if notifier is not None:
            for result in results:
                if result.result == "failed" and not result.pushed:
                    await notifier.notify(postcheck.push_text(result))
                    await asyncio.to_thread(postcheck.mark_pushed, upload.root, result)
            if any(r.note == postcheck.SIGN_IN_AGAIN for r in results) and await asyncio.to_thread(
                    postcheck.first_sign_in_note_today, upload.root, now):
                await notifier.notify("The post check can't read YouTube: sign in again.")
        return postcheck.summary_line(results)

    async def publish_check(self) -> str:
        return await _guard("publish_check", self._publish_check)

    async def _publish_check(self) -> str:
        """Read-only (#1102): GET only, no login, no LLM. One push per failed item; the line is the day summary's
        "publish check" line. No runsheet yet is "not built yet"."""
        ctx = self._ctx()
        if not await asyncio.to_thread(publish_runsheet.all_sheets, self.publish_root):
            raise NotBuiltYet("no runsheets yet")
        now = _jobs.datetime.now().astimezone()
        fetcher = self.publish_fetcher or publish_fetch.AiohttpFetcher()
        results = await publish_check.check_due(self.publish_root, fetcher, now)
        notifier = getattr(ctx, "notifier", None)
        if notifier is not None:
            for result in results:
                if result.result == "failed" and not result.pushed:
                    await notifier.notify(publish_check.push_text(result), budget="office")
                    await asyncio.to_thread(publish_check.mark_pushed, self.publish_root, result)
        youtube: list[postcheck.Result] = []
        skills = getattr(ctx.assistant, "skills", None) or []
        upload = next((s for s in skills if s.name == "youtube_upload"), None)
        if upload is not None:  # saved results only: no call to YouTube, no push
            youtube = await asyncio.to_thread(postcheck.saved_results, upload.root, now)
        return publish_check.summary_line(results, youtube)

    async def niche_scan(self) -> str:
        return await _guard("niche_scan", self._niche_scan)

    async def _niche_scan(self) -> str:
        """Read-only: it saves a file and nothing else, so no `ask_ok`. The line has a score, never money."""
        brain = workbrain.current()
        if brain is None:
            raise NotBuiltYet("no work brain")
        folder = niche_folder(self.context())
        today = _jobs.datetime.now().date()
        inputs = await asyncio.to_thread(niche.load_inputs, folder, today)
        result = await niche.scan(brain, folder, inputs, today)
        return f"niche scan saved, top score {result.top_score}"

    async def apify_check(self) -> str:
        return await _guard("apify_check", self._apify_check)

    async def _apify_check(self) -> str:
        """Last month's Apify earnings (#1073): read-only, cached by the skill, and the line has no amount."""
        apify = self._skill(self._ctx(), "apify", "the Apify check")
        try:
            return await apify.check(apify.month_for("last"))
        except ApifyNotConnected:
            raise NotBuiltYet("no Apify export saved yet") from None
        except NoEarningsApi:
            raise NotBuiltYet("Apify has no earnings call for ARVEX yet") from None

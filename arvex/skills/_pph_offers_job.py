"""The PeoplePerHour offer fill as a background job (#1077): window state, the finish line and the day's mark.

It runs as a job of ARVEX's job list (`pool.start_job`), so the kill switch cancels it and "stop the browser"
stops it like any browser fill. A failed or stopped fill isn't counted, so it can be tried again the same day.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from ..browser import BrowserPool, BrowserUnavailable, BrowserWindow
from ..browser.fields import FillReport
from ..browser.pool import BUSY_STATES, CLOSED, DONE, FAILED, FILLING, JOB_PREFIX, STILL_FILLING, STOPPED
from ..browser.pool_lines import FINISH_FAILED, NO_BACKGROUND
from ..freelance.pph_offers import Offer
from ._pph_offers_fill import FILL_SECONDS, fill_offer
from ._pph_offers_words import SPOKEN, finish_line

log = logging.getLogger("arvex.skills.pph_offers")


def start(pool: BrowserPool, window: BrowserWindow, offer: Offer,
          on_filled: Callable[[], Awaitable[None]]) -> None:
    """Run the fill in the background, as a job the kill switch and "stop the browser" stop."""
    if window.state in BUSY_STATES:
        raise BrowserUnavailable(STILL_FILLING.format(site=window.name))

    async def work() -> None:
        await _run(pool, window, offer, on_filled)

    before, window.state, window.last_report = window.state, FILLING, None
    try:
        if pool.start_job is not None:
            pool.start_job(JOB_PREFIX + f"filling {window.name}", work)
        else:
            window.fill = asyncio.create_task(work(), name="arvex-pph-offer")
            window.fill.add_done_callback(lambda t: t.cancelled() or t.exception())
    except Exception as exc:  # the job list is full, or the kill switch is on
        log.info("Couldn't start the People Per Hour fill (%s)", type(exc).__name__)
        window.state = before
        raise BrowserUnavailable(NO_BACKGROUND) from exc


async def _run(pool: BrowserPool, window: BrowserWindow, offer: Offer,
               on_filled: Callable[[], Awaitable[None]]) -> None:
    line = ""
    try:
        result = await asyncio.wait_for(fill_offer(window.session, offer, stopped=lambda: window.state == STOPPED),
                                        FILL_SECONDS)
    except asyncio.CancelledError:
        window.state = STOPPED
        raise
    except BrowserUnavailable as exc:
        log.info("People Per Hour fill stopped: %s", exc.line)
        window.state = CLOSED if window.session.page is None else FAILED
        line = FINISH_FAILED.format(site=window.name)
    except Exception as exc:  # a timeout or a broken page never takes ARVEX with it
        log.warning("People Per Hour fill failed (%s)", type(exc).__name__)
        window.state = FAILED
        line = FINISH_FAILED.format(site=window.name)
    else:
        stopped = result.stopped or window.state == STOPPED
        # For "what are you working on": spoken labels only, never values.
        window.last_report = FillReport(filled=[SPOKEN[k] for k in SPOKEN if k in result.filled],
                                        not_found=[SPOKEN[k] for k in result.not_found],
                                        skipped=[(SPOKEN[k], "yours") for k in result.skipped],
                                        stopped=stopped, total=len(SPOKEN))
        if stopped:
            window.state = STOPPED  # "stop the browser" already said so; the day isn't counted
        else:
            window.state = DONE
            log.info("People Per Hour Day %d: filled %s", offer.day, ", ".join(sorted(result.filled)) or "nothing")
            if {"title", "description"} <= result.filled:
                await on_filled()
            line = finish_line(offer, result.not_found, result.skipped, result.before, result.captcha,
                               result.moved)
    if line and pool.say is not None:
        try:
            await pool.say(line)
        except Exception as exc:
            log.warning("Couldn't say the People Per Hour finish line (%s)", type(exc).__name__)

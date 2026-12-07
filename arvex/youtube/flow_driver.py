"""Drives Google Flow in ARVEX's own Chrome for the clip chain (#1109). Fixed steps, no model in the loop.

`FlowDriver` is the small Protocol `flow.run_chain` uses; tests pass a fake. `PlaywrightFlowDriver` is the real one. It
attaches to ARVEX's own Chrome profile (Dilshan signs in to Google there himself; ARVEX never sees the password) and
may only:

- stay on `https://labs.google/fx/.../tools/flow` (any other page stops the run, and a Google sign-in page is
  "signed out", never touched);
- press the buttons named in `SEL` (the prompt box, the model, length, ratio and output pickers, Generate and Download).
  Before each press the element's own text is read, and a payment word in it (buy, upgrade, subscribe, add credits,
  payment) stops the run without the click;
- stop, without clicking, when any dialog mentions payment, or the page asks for a human check;
- set ONE file input, to a PNG inside the Short's `clips/` folder (the previous clip's last frame);
- save ONE download, straight into `clips/` (never the Downloads folder).

It presses Generate at most once per `make_clip` and never retries. Every selector is in `SEL`: **they have not been
checked against the live Flow page** (Google doesn't document them), so the first real run is the check; a lookup that
fails raises `FlowPageChanged` and the run stops. Playwright is only used through the page methods named below, so
the fake page in the tests can stand in for it.

`SEL`, the word lists, `flow_url_ok` and the page guards live in `flow_page.py` (#1768). Every name there is imported
back here, so `from arvex.youtube.flow_driver import X` keeps working.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Protocol

from .flow import (  # noqa: F401
    FlowClipFailed,
    FlowClipTimeout,
    FlowCostUnread,
    FlowError,
    FlowHumanCheck,
    FlowPageChanged,
    FlowPaidDialog,
    FlowSignedOut,
    FlowUnreachable,
)
from .flow_page import (  # noqa: F401
    _FLOW_PATH,
    ACTION_MS,
    DOWNLOAD_SECONDS,
    FAIL_WORDS,
    FLOW_HOST,
    FLOW_URL,
    HUMAN_WORDS,
    NAV_MS,
    NUMBER,
    PAID_WORDS,
    POLL_SECONDS,
    PRESSABLE,
    SEL,
    FlowPageGuards,
    flow_url_ok,
)

log = logging.getLogger(__name__)


class FlowDriver(Protocol):
    async def open(self) -> None:
        """Open Flow. FlowSignedOut or FlowPageChanged when it isn't usable."""

    async def credits_left(self) -> int:
        """The credits Flow shows. FlowPageChanged when unreadable."""

    async def clip_cost(self, model: str) -> int:
        """The credits one clip costs with the options set. FlowCostUnread when it can't be read."""

    async def make_clip(self, prompt: str, seconds: int, start_image: Path | None, out: Path,
                        timeout: float) -> None:
        """One Generate press at most, then save the clip to `out`. FlowError on any failure; never retries."""


Connect = Callable[[], Awaitable[tuple[Any, Any]]]


class PlaywrightFlowDriver(FlowPageGuards):
    """`connect()` returns (context, page) in ARVEX's Chrome (the browser skill's `PlaywrightConnector`)."""

    def __init__(self, connect: Connect, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._connect = connect
        self._sleep = sleep
        self._clock = clock
        self._page: Any = None
        self._configured = False  # model, length, ratio and outputs set since the last open()

    # --- the Protocol ---

    async def open(self) -> None:
        try:
            _, self._page = await self._connect()
            self._configured = False
            await self._page.goto(FLOW_URL, wait_until="domcontentloaded", timeout=NAV_MS)
        except FlowError:
            raise
        except Exception as exc:
            raise FlowUnreachable("couldn't open Flow") from exc
        page = await self._check()
        if await page.locator(SEL["signin"]).count():
            raise FlowSignedOut("a sign-in button is showing")

    async def credits_left(self) -> int:
        page = await self._check()
        found = NUMBER.search(await self._text(page, "credits"))
        if found is None:
            raise FlowPageChanged("credits unreadable")
        return int(found.group(1).replace(",", ""))

    async def clip_cost(self, model: str) -> int:
        if model != "lite":
            raise FlowCostUnread("only the Lite model is set up")
        page = await self._check()
        try:
            await self._set_options(page, with_frames=False)
            found = NUMBER.search(await self._text(page, "cost"))
        except FlowPageChanged as exc:
            raise FlowCostUnread(str(exc)) from exc
        if found is None:
            raise FlowCostUnread("no cost shown")
        return int(found.group(1))

    async def _set_options(self, page: Any, with_frames: bool) -> None:
        if not self._configured:  # once per open: pressing the settings button again could close them
            await self._press("settings")
            for key in ("model_lite", "seconds_8", "ratio_916", "outputs_1"):
                await self._press(key)
            self._configured = True
        await self._press("mode_frames" if with_frames else "mode_text")

    async def make_clip(self, prompt: str, seconds: int, start_image: Path | None, out: Path,
                        timeout: float) -> None:
        if seconds != 8:
            raise FlowClipFailed("only 8 second clips are set up")
        clips = self._clips_dir(out)
        page = await self._check()
        await self._set_options(page, with_frames=start_image is not None)
        if start_image is not None:
            await self._attach(page, clips, start_image)
        try:
            await page.locator(SEL["prompt"]).first.fill(prompt, timeout=ACTION_MS)
        except Exception as exc:
            raise FlowPageChanged("can't type the prompt") from exc
        before = await page.locator(SEL["video"]).count()
        await self._press("generate")  # the only Generate press of this clip, whatever happens next
        await self._wait(page, before, timeout)
        await self._download(page, out)

    async def _wait(self, page: Any, before: int, timeout: float) -> None:
        """Poll every few seconds for a new video. A dialog about payment, a human check, a sign-out or an error
        ends it; so does the time limit. Never presses anything."""
        deadline = self._clock() + timeout
        while True:
            await self._sleep(POLL_SECONDS)
            await self._check()
            if await page.locator(SEL["video"]).count() > before:
                return
            if FAIL_WORDS.search(await self._text(page, "body")):
                raise FlowClipFailed("Flow reported an error")
            if self._clock() >= deadline:
                raise FlowClipTimeout("no clip after the time limit")

    async def _download(self, page: Any, out: Path) -> None:
        part = out.with_name(out.name + ".part")
        try:
            async with page.expect_download(timeout=int(DOWNLOAD_SECONDS * 1000)) as info:
                await self._press("download")
                await self._press_if_shown(page, "download_720")
            download = await info.value
            await download.save_as(str(part))
            if not part.is_file() or part.stat().st_size == 0:
                raise FlowClipFailed("the download was empty")
            os.replace(part, out)
        except FlowError:
            part.unlink(missing_ok=True)
            raise
        except Exception as exc:
            part.unlink(missing_ok=True)
            raise FlowClipFailed("the download failed") from exc

"""The animated scenes of a long video (#1114): one silent 1920x1080, 30 fps, H.264 clip per chapter.

A scene is an HTML template (`web/youtube/scenes/<kind>.html`) driven by our own frame clock. The templates run no
timers: they build Web Animations and pause them, and the renderer calls `window.arvexSeek(ms)` and takes a JPEG
screenshot. Frames are taken only inside the motion windows (the entrance, each step reveal, the exit); between them
the last frame is held as a still that ffmpeg encodes. So an 8-minute video needs about a thousand screenshots, not
14,400, and the render is the same every time, however busy the PC is.

The renderer is Playwright driving the Edge (or Chrome) already on the PC, headless, in a temporary profile of its
own: never ARVEX's browser or its profile. Every request but the template's own file and `data:` URLs is aborted,
the templates carry a CSP, and script text goes in as JSON and is set with `textContent` only (never HTML, a URL or a
path). Nothing is fetched while rendering. No paid service, no API key.

The frame plan lives in `scenes_plan.py` and the browser's priority in `scenes_priority.py` (#1768). Every name there
is imported back here, so `from arvex.youtube.scenes import X` keeps working.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
from pathlib import Path
from typing import Protocol

from ..config import PROJECT_ROOT
from .ffmpeg import Runner, run_ffmpeg
from .longscript import chapters_of  # noqa: F401
from .longvoice import ENTRANCE, EXIT, REVEAL, ChapterTime  # noqa: F401
from .scenes_plan import FPS, HEIGHT, WIDTH, frame_durations, frame_times, plan_windows, scene_data  # noqa: F401
from .scenes_priority import BELOW_NORMAL_PRIORITY_CLASS, child_pids, lower_priority  # noqa: F401

log = logging.getLogger(__name__)

TEMPLATES = PROJECT_ROOT / "web" / "youtube" / "scenes"
RENDER_TIMEOUT = 900.0  # one scene
ENCODE_TIMEOUT = 600.0
JPEG_QUALITY = 90


class SceneError(Exception):
    """A scene couldn't be made. The message is plain words that are safe to speak or log (never script text)."""


class SceneRenderer(Protocol):
    async def render(self, kind: str, data: dict, windows: list[tuple[int, int]], seconds: float,
                     out: Path) -> None:
        """Make the silent clip `out` of `seconds`, showing `data` in the `kind` template and moving only inside
        `windows` (milliseconds). Raises SceneError."""
        ...


def allowed_url(url: str, template_url: str) -> bool:
    """The only requests the scene page may make: its own template file and `data:` URLs."""
    return url == template_url or url.startswith("data:")


def template_path(kind: str) -> Path:
    if kind not in ("title", "tool", "steps", "outro"):
        raise SceneError("there is no scene of that kind")
    return TEMPLATES / f"{kind}.html"


def missing_reason() -> str | None:
    """Why this PC can't render scenes (a short line to speak), or None when it can."""
    try:
        import playwright  # noqa: F401
    except ImportError:
        return "Playwright isn't installed"
    if _browser_exe() is None:
        return "Edge isn't installed"
    return None


def _browser_exe() -> Path | None:
    from ..apps import find_chrome, find_edge

    edge = find_edge()
    if edge is not None:
        return edge
    chrome = find_chrome()
    return Path(chrome) if chrome else None


class EdgeRenderer:
    """The real renderer: Playwright with the Edge already on the PC (Chrome if there is no Edge)."""

    def __init__(self, runner: Runner = run_ffmpeg) -> None:
        self.runner = runner
        self.blocked = 0  # requests refused so far, for the tests and the log

    async def render(self, kind: str, data: dict, windows: list[tuple[int, int]], seconds: float,
                     out: Path) -> None:
        try:
            await asyncio.wait_for(self._render(kind, data, windows, seconds, out), RENDER_TIMEOUT)
        except asyncio.TimeoutError:
            raise SceneError("a scene took too long to draw") from None

    async def _render(self, kind: str, data: dict, windows: list[tuple[int, int]], seconds: float,
                      out: Path) -> None:
        template = template_path(kind)
        if not template.is_file():
            raise SceneError("a scene template is missing")
        template_url = template.resolve().as_uri()
        frames = out.parent / f".{out.stem}-frames"
        await asyncio.to_thread(shutil.rmtree, frames, True)
        frames.mkdir(parents=True)
        try:
            times = frame_times(windows, seconds)
            if not times:
                raise SceneError("a scene has no frames to draw")
            await self._shoot(template_url, data, times, frames)
            listing = frames / "frames.txt"
            lines = []
            for n, length in enumerate(frame_durations(times, seconds)):
                lines += [f"file 'frame-{n:05d}.jpg'", f"duration {length:.5f}"]
            lines.append(f"file 'frame-{len(times) - 1:05d}.jpg'")
            listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
            tmp = out.with_name(f".{out.stem}.tmp.mp4")
            await self.runner(["-f", "concat", "-safe", "0", "-i", str(listing),
                               "-vf", f"fps={FPS},scale={WIDTH}:{HEIGHT},format=yuv420p", "-an", "-c:v", "libx264",
                               "-preset", "veryfast", "-crf", "20", "-movflags", "+faststart", str(tmp)],
                              ENCODE_TIMEOUT)
            os.replace(tmp, out)
        finally:
            await asyncio.to_thread(shutil.rmtree, frames, True)

    async def _shoot(self, template_url: str, data: dict, times: list[float], frames: Path) -> None:
        from playwright.async_api import Error as PlaywrightError
        from playwright.async_api import async_playwright

        async def gate(route) -> None:
            if allowed_url(route.request.url, template_url):
                await route.continue_()
            else:
                self.blocked += 1
                await route.abort()

        async with async_playwright() as pw:
            already = await asyncio.to_thread(child_pids)  # the face window and the rest keep their priority
            browser = None
            for channel in ("msedge", "chrome"):
                try:
                    browser = await pw.chromium.launch(channel=channel, headless=True, args=["--disable-extensions"])
                    break
                except PlaywrightError:
                    continue
            if browser is None:
                raise SceneError("Edge isn't installed")
            try:
                await asyncio.to_thread(lower_priority, None, already)
                context = await browser.new_context(viewport={"width": WIDTH, "height": HEIGHT},
                                                    device_scale_factor=1, service_workers="block",
                                                    accept_downloads=False)
                await context.route("**/*", gate)
                page = await context.new_page()
                await page.goto(template_url)
                await page.evaluate("data => window.arvexFill(data)", data)
                for n, t in enumerate(times):
                    await page.evaluate("ms => window.arvexSeek(ms)", t)
                    await page.screenshot(path=str(frames / f"frame-{n:05d}.jpg"), type="jpeg",
                                          quality=JPEG_QUALITY)
            except PlaywrightError as exc:
                log.warning("Scene render failed (%s)", type(exc).__name__)
                raise SceneError("the browser couldn't draw a scene") from None
            finally:
                await browser.close()

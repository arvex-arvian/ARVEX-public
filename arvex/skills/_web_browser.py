"""The web skill's browser: the default browser or a Chrome window, and the blocking open steps of `Web`, as a
mixin. Split from web.py (#1748)."""

from __future__ import annotations

import os
import subprocess
import threading
from collections.abc import Sequence
from typing import Protocol

from ..apps import chrome_window_args
from ..monitors import Monitor, missing_screen, screen_by_number, window_box
from ._web_phrases import _NUMBER_WORDS
from ._web_sites import NO_CHROME, Site


class Browser(Protocol):
    def open(self, url: str) -> None: ...

    def start(self, args: list[str]) -> None: ...  # a Chrome command line from `chrome_window_args`


class RealBrowser:
    """The default browser through Windows. No webbrowser-module fallbacks that might start another one."""

    def open(self, url: str) -> None:
        os.startfile(url)  # type: ignore[attr-defined]  # Windows only

    def start(self, args: list[str]) -> None:
        subprocess.Popen(args)  # a list, never a shell


def _no_screens() -> list[Monitor]:
    return []


def _no_chrome() -> str | None:
    return None


class _OpenMixin:
    """`_open`, `_partial` and `_open_many` of `Web`."""

    def _open(self, url: str, screen: int | None) -> tuple[str | None, bool]:
        """Blocking. Opens `url` (a checked table address); returns a line that replaces the usual reply, if any."""
        if screen is None:
            self.browser.open(url)
            return None, True
        monitors = self.screens()
        monitor = screen_by_number(monitors, screen)
        if monitor is None:
            return missing_screen(monitors), False
        exe = self.chrome()
        if exe is None:
            self.browser.open(url)
            return NO_CHROME, True
        self.browser.start(chrome_window_args(exe, window_box(monitor, monitors), url, self.chrome_profile))
        return None, True

    @staticmethod
    def _partial(sites: Sequence[Site], opened: list[bool]) -> str:
        done = (opened + [False] * len(sites))[:len(sites)]
        failed = [s.name for s, d in zip(sites, done, strict=True) if not d]
        if len(failed) == len(sites):
            return "I couldn't open the reports."
        return f"I opened {len(sites) - len(failed)} of {len(sites)}; {' and '.join(failed)} didn't open."

    def _open_many(self, urls: list[str], screen: int | None, opened: list[bool],
                   stop: threading.Event) -> tuple[str | None, bool]:
        """Blocking. Returns a line that replaces the usual reply (and whether that is a success), if any."""
        said = None
        if screen is not None:
            monitors = self.screens()
            monitor = screen_by_number(monitors, screen)
            if monitor is None:
                return missing_screen(monitors), False
            exe = self.chrome()
            if exe is not None:
                self.browser.start(chrome_window_args(exe, window_box(monitor, monitors), urls, self.chrome_profile))
                opened.extend([True] * len(urls))
                return None, True
            said = NO_CHROME
        for i, url in enumerate(urls):
            if stop.is_set():
                break
            if i and self.tab_gap and stop.wait(self.tab_gap):
                break  # stopped during the gap
            try:
                self.browser.open(url)
                opened.append(True)
            except OSError:
                opened.append(False)
        return said, True


def _count_word(n: int) -> str:
    return next((w for w, v in _NUMBER_WORDS.items() if v == n), str(n))

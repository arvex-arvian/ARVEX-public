"""`BrowserWindow`, one window of the pool, and `PoolFull` (#1035), moved out of `pool.py` (#1736)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Protocol

from .browser_session import BrowserSession
from .fields import FillReport
from .page import BrowserSite
from .pool_lines import (
    BUSY_STATES,
    CLOSED,
    DONE,
    FAILED,
    FILLING,
    LIMIT,
    OPENING,
    STOPPED,
    WAITING_YES,
    number_word,
    say_list,
)

Position = tuple[int, int]


class PoolFull(RuntimeError):
    """Three windows are live and a fourth was asked for. `line` is what ARVEX says; nothing opened."""

    def __init__(self, names: list[str]) -> None:
        self.line = LIMIT.format(sites=say_list(names))
        super().__init__(self.line)


class WindowConnector(Protocol):
    """What the pool needs from `PlaywrightConnector`: open a window in the background and label it."""

    async def new_window(self, position: Position | None, label: str) -> tuple[Any, Any]: ...


@dataclass
class BrowserWindow:
    key: str
    site: BrowserSite
    session: BrowserSession
    screen: int | None = None
    task: str | None = None
    state: str = OPENING
    last_report: FillReport | None = None
    line: str = ""  # what opening it said
    fill: asyncio.Task | None = field(default=None, repr=False)

    @property
    def name(self) -> str:
        return self.site.name

    def counts(self) -> tuple[int, int]:
        """(done, total) fields: live while filling, from the last report afterwards."""
        if self.state in BUSY_STATES and self.session.busy:
            return self.session.progress
        if self.last_report is not None:
            return len(self.last_report.filled), self.last_report.total
        return self.session.progress

    def clause(self, button: str = "") -> str:
        """One spoken clause for "what are you working on"."""
        name, (done, total) = self.name, self.counts()
        if self.state == OPENING:
            return f"{name}: opening."
        if self.state == FILLING:
            return f"{name}: {number_word(done)} of {number_word(total)} fields filled."
        if self.state == WAITING_YES:
            return f"{name}: waiting for your yes to press {button or 'a button'}."
        if self.state == DONE:
            report = self.last_report
            left = 0 if report is None else len(report.not_found) + len(report.skipped)
            blank = f" I left {number_word(left)} blank." if left else ""
            return f"{name}: filled and waiting for you to check.{blank}"
        if self.state == STOPPED:
            if not done:
                return f"{name}: stopped."
            return f"{name}: stopped after {number_word(done)} of {number_word(total)}."
        if self.state == FAILED:
            return f"{name}: it didn't load, so I've left it."
        if self.state == CLOSED:
            return f"{name}: you closed that one."
        return f"{name}: open, nothing to fill yet."

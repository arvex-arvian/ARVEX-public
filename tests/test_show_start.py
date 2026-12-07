"""The start-up wake show waits for ARVEX's windows (#1982), so the sand isn't drawn before they open."""

import asyncio

import pytest

from arvex.startup import show_start
from arvex.startup.show_start import when_windows_up


@pytest.fixture(autouse=True)
def _waits(monkeypatch):
    monkeypatch.setattr(show_start, "WAIT", True)


def test_it_waits_for_the_windows_then_starts_once():
    seen, started = iter([[], [1], [1, 2]]), []
    asyncio.run(when_windows_up(lambda: started.append(1), windows=lambda: next(seen), settle=0, step=0))
    assert started == [1]


def test_it_starts_anyway_when_the_windows_never_come():
    started = []
    asyncio.run(when_windows_up(lambda: started.append(1), windows=lambda: [], max_wait=0.05, step=0.01))
    assert started == [1]

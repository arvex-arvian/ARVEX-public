"""Shared fakes for game mode's tests (#1944): fake black screens, a gap sleep the test opens by hand, and a game
mode skill wired to a fake desk bridge and fake monitors. No window, process, socket or desk."""

import asyncio
import tempfile
from pathlib import Path
from types import SimpleNamespace

from arvex.skills import SkillContext
from arvex.skills._mode_desk import ModeDesk
from arvex.skills._mode_stopfile import StopFile
from arvex.skills.desk import DeskSkill
from arvex.skills.game_mode import GameModeSkill
from arvex.tools.policy import ToolPolicy, deny_all

from .test_sand_route import DILSHAN
from .test_skill_desk import FakeBridge


class FakeBlack:
    available = True

    def __init__(self, hang=False, n=None):
        self.shows, self.hides, self.warms, self.closed, self.up, self.n = [], 0, 0, False, False, n
        self.release = asyncio.Event()
        if not hang:
            self.release.set()

    async def warm(self):
        self.warms += 1

    async def show(self, rects):
        self.shows.append(sorted(rects))
        await self.release.wait()
        self.up = True
        return len(rects) if self.n is None else self.n

    async def hide(self):
        self.hides += 1
        self.up = False
        return True

    async def close(self):
        self.closed, self.up = True, False


class Gap:
    """The sleep between the wake tap and the preset tap: it waits until the test calls `open()`."""

    def __init__(self):
        self.asked, self._open = [], asyncio.Event()

    async def __call__(self, seconds):
        self.asked.append(seconds)
        await self._open.wait()

    def open(self):
        self._open.set()


def temp_stop(every=0.01):
    """A stop file in a fresh temp folder, looked at every 10 ms, so no test touches the real `data/game.stop`."""
    return StopFile(Path(tempfile.mkdtemp(prefix="arvex-game-stop-")) / "game.stop", every=every)


def build(monitors=DILSHAN, url=True, paused=False, voice_lock="off", speaker=None, black=None, bridge=None,
          stop=None):
    bridge = bridge or FakeBridge()
    brain = SimpleNamespace(policy=ToolPolicy(voice_lock=voice_lock), confirm=deny_all,
                            pause=SimpleNamespace(paused=paused))
    desk = DeskSkill(bridge)
    ctx = SkillContext(assistant=SimpleNamespace(skills=[desk], brain=brain), speaker=speaker)
    desk.setup(ctx)
    if not url:
        desk.bridge = None
    gap = Gap()
    game = GameModeSkill(screens=black or FakeBlack(), monitors=lambda: monitors,
                         desk=ModeDesk(ctx, clock=lambda: 0.0, sleep=gap), stop_file=stop or temp_stop())
    assert game.setup(ctx)
    ctx.assistant.skills.append(game)
    return SimpleNamespace(game=game, bridge=bridge, black=game.screens, gap=gap, ctx=ctx, brain=brain)


async def say(g, text):
    request = g.game.match(text)
    assert request is not None, text
    return await g.game.run(g.ctx, request)


async def settle(check, timeout=1.0):
    async def wait():
        while not check():
            await asyncio.sleep(0.005)

    await asyncio.wait_for(wait(), timeout)

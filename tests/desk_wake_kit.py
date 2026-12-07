"""Shared fakes for the desk-on-wake tests (#1666): fake bridge, clock, skills wired as the assistant does."""

from types import SimpleNamespace

from arvex.skills import SkillContext
from arvex.skills.desk import DeskSkill
from arvex.skills.desk_wake import DeskAutoSkill
from arvex.tools.policy import ToolPolicy


class FakeBridge:
    def __init__(self, ok=True):
        self.ok, self.presses, self.stops = ok, [], 0

    async def press(self, button, ms):
        self.presses.append((button, ms))
        return self.ok

    async def stop(self):
        self.stops += 1
        return True


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Nap:
    """The gap between a preset's two taps (#1945), without waiting: records each wait, then runs `then` if set."""

    def __init__(self, then=None):
        self.slept, self.then = [], then

    async def __call__(self, seconds):
        self.slept.append(seconds)
        if self.then is not None:
            await self.then()


def make(tmp_path, bridge=None, say_yes=True, paused=False, show=None, enabled=None, nap=None):
    """A desk skill with a fake bridge and the desk_wake skill, wired together as the assistant does."""
    pushed: list[str] = []
    clock = Clock()
    policy = ToolPolicy(enabled=enabled)
    asked: list[dict] = []

    async def confirm(tool, args, *rest, **kw):
        asked.append(args)
        return say_yes

    brain = SimpleNamespace(policy=policy, confirm=confirm, pause=SimpleNamespace(paused=paused))
    skills: list = []
    ctx = SkillContext(assistant=SimpleNamespace(brain=brain, skills=skills),
                       notifier=SimpleNamespace(notify=lambda text: _push(pushed, text)))
    desk = DeskSkill(bridge, clock=clock, sleep=nap or Nap())
    desk.setup(ctx)
    skill = DeskAutoSkill(settings_file=tmp_path / "desk_wake.json", clock=clock)
    skill.setup(ctx)
    skill.mover.clock = clock
    skills.extend([skill, desk] + ([show] if show else []))
    return skill, desk, bridge, clock, pushed, asked, ctx


async def _push(pushed, text):
    pushed.append(text)


async def settle(task):
    if task is not None:
        await task


async def noop(text):
    pass

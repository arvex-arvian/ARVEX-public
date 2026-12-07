"""The opening music waits for the wake show's sand (24 Nov): never in the dark, never on the follower."""

import asyncio

from arvex.skills._show_room import START_IN_MS, NoDesk, NoScreens, RoomShow, ShowSettings
from arvex.startup.opening_wait import opening_may_play

from .test_room_show import FakeLights


class Skill:
    name = "room_show"

    def __init__(self, scenes=True, follows=False):
        async def push(text):
            pass

        self.show = RoomShow(NoScreens(), FakeLights(), NoDesk(), ShowSettings(scenes=scenes), push)
        self.show.follows = follows


async def test_it_waits_for_the_sand():
    skill = Skill()
    task = asyncio.create_task(opening_may_play([skill]))
    await asyncio.sleep(0.05)
    assert not task.done()
    skill.show.began.set()
    assert await asyncio.wait_for(task, 1) is True


async def test_it_gives_up_waiting_and_plays():
    assert await opening_may_play([Skill()], limit=0.02) is True


async def test_no_show_plays_at_once_and_the_follower_never_does():
    assert await opening_may_play([]) is True
    assert await opening_may_play([Skill(scenes=False)]) is True
    assert await opening_may_play([Skill(follows=True)]) is False


async def test_the_show_says_when_its_sand_has_begun():
    skill = Skill()
    await skill.show.wake("start")
    assert not skill.show.began.is_set()  # the play message is out, the sand starts START_IN_MS later
    await asyncio.wait_for(skill.show.began.wait(), START_IN_MS / 1000 + 1)

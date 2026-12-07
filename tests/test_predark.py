"""Black at the click (#1996): up until ARVEX's show takes it down, never for good. No real windows."""

import asyncio

from arvex.skills._predark import hold, release


class Black:
    def __init__(self, up=4):
        self.up, self.log = up, []

    async def show(self, rects):
        self.log.append("show")
        return self.up

    async def hide(self):
        self.log.append("hide")

    async def close(self):
        self.log.append("close")


async def test_black_until_the_show_releases_it(tmp_path):
    flag, black = tmp_path / "data" / "predark.flag", Black()
    task = asyncio.create_task(hold(black, [(0, 0, 1, 1)], flag, poll=0.01))
    await asyncio.sleep(0.05)
    assert black.log == ["show"] and flag.exists()
    release(flag)
    await asyncio.wait_for(task, 1)
    assert black.log == ["show", "hide", "close"]


async def test_it_ends_by_itself_after_the_limit(tmp_path):
    flag, black = tmp_path / "predark.flag", Black()
    await asyncio.wait_for(hold(black, [(0, 0, 1, 1)], flag, limit=0.05, poll=0.01), 1)
    assert black.log[-2:] == ["hide", "close"] and not flag.exists()


async def test_no_screens_or_no_helper_ends_at_once(tmp_path):
    for rects, up in (([], 4), ([(0, 0, 1, 1)], 0)):
        black, flag = Black(up), tmp_path / "predark.flag"
        await asyncio.wait_for(hold(black, rects, flag), 1)
        assert black.log[-1] == "close" and not flag.exists()


def test_releasing_twice_is_fine(tmp_path):
    release(tmp_path / "none.flag")

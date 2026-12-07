"""The other PC is asked again when a quiet link loses the first hello (24 Nov: PRIVATE stayed lit on sleep)."""

import pytest

from arvex.skills import _show_joined
from arvex.skills._show_joined import JoinedScreens
from arvex.skills._show_link import PeerCheck

LOST, OK = PeerCheck(False, "follower unreachable"), PeerCheck(True, "")


class Link:
    def __init__(self):
        self.sent = []

    async def send(self, msgs):
        self.sent += [m["type"] for m in msgs]


class Local:
    cfg = None


def joined(answers):
    screens, asked = JoinedScreens(Local(), Link()), []

    async def check(timeout=0.8):
        asked.append(1)
        found = answers[min(len(asked), len(answers)) - 1]
        screens._hello = "n" if found.ok else None
        return found

    screens.peer_check = check
    return screens, screens.link, asked


async def test_a_sleep_asks_again_until_the_other_pc_answers():
    screens, link, asked = joined([LOST, LOST, LOST, OK])
    await screens.sleep()
    assert len(asked) == 4 and link.sent == ["show_sleep", "show_sleep"] and screens.peer_tries > 1


@pytest.mark.parametrize(("what", "tries"), [("sleep", _show_joined.SLEEP_TRIES), ("dark", _show_joined.DARK_TRIES)])
async def test_it_gives_up_and_says_so(what, tries, caplog):
    screens, link, asked = joined([LOST])
    await (screens.sleep() if what == "sleep" else screens.dark(True))
    assert len(asked) == tries and link.sent == [] and "follower unreachable" in caplog.text


async def test_another_route_is_not_asked_twice():
    screens, _, asked = joined([PeerCheck(False, "route mismatch on DILSHAN")])
    await screens.sleep()
    assert len(asked) == 1 and screens.peer_tries == 1

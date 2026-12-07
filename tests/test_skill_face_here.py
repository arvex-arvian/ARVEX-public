""""Show your face here" and "where is your face?" (#1996): the waiting laptop opens its face at once, and ARVEX
says which laptop has the face and why. A fake watcher state and windows; no Claude call."""

from types import SimpleNamespace

import pytest

from arvex.skills import SkillContext
from arvex.skills.face_here import SAID_ALREADY, SAID_CANT_OPEN, SAID_HERE, SAID_OPENING, FaceHereSkill
from arvex.startup.face_wait import HERE, SOLO, FaceWait


@pytest.mark.parametrize("text", ["ARVEX, show your face here", "open your face here please",
                                  "Could you put your face on this laptop?", "show yourself here",
                                  "bring the face here", "show your face here too"])
def test_show_your_face_here_wordings(text):
    assert FaceHereSkill().match(text) == "here"


@pytest.mark.parametrize("text", ["ARVEX, where is your face?", "where's your face", "which laptop has your face",
                                  "which PC is your face on"])
def test_where_is_your_face_wordings(text):
    assert FaceHereSkill().match(text) == "where"


@pytest.mark.parametrize("text", ["put your face on screen 3", "which screen are you on", "show me the weather here",
                                  "where is my phone"])
def test_other_requests_are_left_alone(text):
    assert FaceHereSkill().match(text) is None


def ctx(wait=None):
    return SkillContext(assistant=SimpleNamespace(face_wait=wait) if wait else SimpleNamespace())


async def test_the_waiting_laptop_opens_its_face_at_once():
    placed = []

    async def place(face):
        placed.append(face)
        return True

    wait = FaceWait("dilshan", False)
    wait.place = place
    assert await FaceHereSkill().run(ctx(wait), "here") == SAID_OPENING
    assert placed == [True] and wait.state == HERE
    assert await FaceHereSkill().run(ctx(wait), "here") == SAID_ALREADY
    assert await FaceHereSkill().run(ctx(wait), "where") == "My face is here, because you asked for it."


async def test_a_face_that_won_t_open_is_said_and_can_be_asked_for_again():
    opens = [False, True]

    async def place(face):
        return opens.pop(0)

    wait = FaceWait("dilshan", False)
    wait.state = SOLO  # the solo face's window failed to open after the wait
    wait.place = place
    assert await FaceHereSkill().run(ctx(wait), "here") == SAID_CANT_OPEN
    assert await FaceHereSkill().run(ctx(wait), "here") == SAID_OPENING and wait.face_open


async def test_the_face_owner_says_it_is_already_here():
    owner = FaceWait("dilshan", True)
    assert await FaceHereSkill().run(ctx(owner), "here") == SAID_ALREADY
    assert "route ends on this PC" in await FaceHereSkill().run(ctx(owner), "where")


async def test_with_the_show_off_the_face_is_on_this_pc():
    assert await FaceHereSkill().run(ctx(), "here") == SAID_ALREADY
    assert await FaceHereSkill().run(ctx(), "where") == SAID_HERE

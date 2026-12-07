"""The follower's windows stay pinned after the sand until a key or click on this PC; the leader's drop as before."""

import asyncio
import subprocess
import time

import pytest

from arvex import update
from arvex.skills import room_show
from arvex.skills.room_show import RoomShowSkill


@pytest.fixture
def pins(monkeypatch):
    calls = []
    monkeypatch.setattr(room_show, "bring_to_front", lambda top: calls.append(top))
    monkeypatch.setattr(room_show, "PIN_AGAIN_S", (0.0,))
    monkeypatch.setattr(room_show, "FRONT_AFTER_S", 0.0)
    monkeypatch.setattr(room_show, "USE_POLL_S", 0.01)
    return calls


def sweep():
    return {"to": time.time() * 1000}


async def test_the_follower_holds_until_used(pins, monkeypatch):
    used = []
    monkeypatch.setattr(room_show, "used_since", lambda when: bool(used))
    skill = RoomShowSkill()
    skill.role = object()
    skill._web_sand(sweep())
    await asyncio.sleep(0.8)
    assert pins and all(pins)
    used.append(1)
    await asyncio.wait_for(skill._holding, 1)
    assert pins[-1] is False


async def test_a_press_before_the_sand_ended_doesnt_count(pins, monkeypatch):
    answers = iter([True, False, False, False])
    monkeypatch.setattr(room_show, "used_since", lambda when: next(answers, False))
    skill = RoomShowSkill()
    skill.role = object()
    skill._web_sand(sweep())
    await asyncio.sleep(0.7)
    assert all(pins)
    skill._holding.cancel()


async def test_the_leader_drops_by_itself(pins):
    RoomShowSkill()._web_sand(sweep())
    await asyncio.sleep(0.7)
    assert pins[-1] is False


def test_the_update_check_never_opens_a_login_or_a_window(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: seen.update(k) or subprocess.CompletedProcess(a, 0, "", ""))
    update._git(tmp_path, "status")
    assert seen["env"]["GCM_INTERACTIVE"] == "never" and seen["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert seen["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)

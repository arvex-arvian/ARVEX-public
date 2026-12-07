"""Another program on the phone port (#1097): the phone server stays off, ARVEX says so once, face and voice go on."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest

from arvex import ports
from arvex.ports import ARVEX, FOREIGN, Holder
from arvex.skills import SkillContext, _phone_port, phone
from arvex.skills.phone import PhoneSkill

NODE = Holder(42, "node.exe", "node recv.js --port 8766", FOREIGN)
SAID = "Something else is using my phone address: node.exe. The phone app won't reach me until it's closed."


class Devices:
    phones: list = []

    def load(self) -> None:
        pass


@pytest.fixture
def serve(monkeypatch):
    """PhoneSkill._serve with fake holders (one per look), a fake site and the lines said."""
    state = SimpleNamespace(holders=[], bind_error=None, bound=0, said=[])
    monkeypatch.setattr(ports, "holder", lambda port: state.holders.pop(0) if state.holders else None)
    monkeypatch.setattr(phone, "STORE", SimpleNamespace(get=lambda: None))

    class Runner:
        def __init__(self, _app) -> None:
            pass

        async def setup(self) -> None:
            pass

        async def cleanup(self) -> None:
            pass

    class Site:
        def __init__(self, _runner, host, port) -> None:
            assert host == "127.0.0.1"

        async def start(self) -> None:
            if state.bind_error is not None:
                raise state.bind_error
            state.bound += 1
            raise asyncio.CancelledError  # stop here instead of serving forever

    async def say(_ctx, line: str) -> bool:
        state.said.append(line)
        return True

    monkeypatch.setattr(phone.web, "AppRunner", Runner)
    monkeypatch.setattr(phone.web, "TCPSite", Site)
    monkeypatch.setattr(phone, "say_when_ready", say)
    skill = PhoneSkill()
    skill.devices = Devices()

    async def run() -> PhoneSkill:
        try:
            await skill._serve(object(), 8766)
        except asyncio.CancelledError:
            pass
        return skill

    state.run = lambda: asyncio.run(run())
    return state


def test_another_program_keeps_the_phone_server_off_and_is_said_once(serve, caplog):
    serve.holders = [NODE]
    with caplog.at_level(logging.ERROR, logger="arvex.skills.phone"):
        skill = serve.run()
    assert serve.said == [SAID] and serve.bound == 0 and skill.ready is False
    assert "node recv.js --port 8766" in caplog.text  # the command line goes to the log, never into speech


@pytest.mark.parametrize("held", [None, Holder(7, "python.exe", "python -m arvex", ARVEX)])
def test_a_free_port_or_another_arvex_binds_as_before(serve, held):
    serve.holders = [held]
    serve.run()
    assert serve.bound == 1 and serve.said == []


def test_a_failed_bind_names_whoever_took_the_port_since(serve, caplog):
    serve.holders = [None, NODE]
    serve.bind_error = OSError(10048, "in use")
    with caplog.at_level(logging.ERROR, logger="arvex.skills.phone"):
        skill = serve.run()
    assert skill.ready is False and serve.said == []
    assert "Set ARVEX_PHONE_PORT to a free one" in caplog.text and "Port 8766 is held by node.exe" in caplog.text


class Assistant:
    def __init__(self, answers: list[bool]) -> None:
        self.answers, self.lines = answers, []

    async def say(self, line: str) -> bool:
        self.lines.append(line)
        return self.answers.pop(0)


async def no_wait(_gap: float) -> None:
    pass


def test_the_line_waits_for_arvex_to_be_ready_then_is_said_once():
    ctx = SkillContext(hub=SimpleNamespace(has_clients=False))
    gaps: list[float] = []
    assistant = Assistant([True])

    async def sleep(gap: float) -> None:
        gaps.append(gap)
        if ctx.assistant is None:
            ctx.assistant = assistant  # set after the skills start, as in ARVEX
        else:
            ctx.hub.has_clients = True  # then the face opens

    assert asyncio.run(_phone_port.say_when_ready(ctx, SAID, sleep=sleep)) is True
    assert assistant.lines == [SAID] and len(gaps) == 2  # no assistant yet, then no face yet, then said


def test_a_line_cut_off_is_not_said_again(caplog):
    ctx = SkillContext(hub=SimpleNamespace(has_clients=True), assistant=Assistant([False, True]))
    with caplog.at_level(logging.WARNING, logger="arvex.skills.phone"):
        assert asyncio.run(_phone_port.say_when_ready(ctx, SAID, sleep=no_wait)) is False
    assert ctx.assistant.lines == [SAID]  # say() is False after a barge-in too: a retry would repeat the line
    assert "wasn't said through" in caplog.text


def test_a_line_that_hangs_counts_as_not_said(monkeypatch):
    class Stuck:
        calls = 0

        async def say(self, _line: str) -> bool:
            Stuck.calls += 1
            await asyncio.Event().wait()
            return True

    monkeypatch.setattr(_phone_port, "SAY_TIMEOUT", 0.01)
    ctx = SkillContext(hub=SimpleNamespace(has_clients=True), assistant=Stuck())
    assert asyncio.run(_phone_port.say_when_ready(ctx, SAID, tries=2, sleep=no_wait)) is False
    assert Stuck.calls == 1


def test_the_line_gives_up_after_its_tries_when_the_face_never_opens(caplog):
    ctx = SkillContext(hub=SimpleNamespace(has_clients=False), assistant=Assistant([]))
    with caplog.at_level(logging.WARNING, logger="arvex.skills.phone"):
        assert asyncio.run(_phone_port.say_when_ready(ctx, SAID, tries=3, sleep=no_wait)) is False
    assert ctx.assistant.lines == [] and "Couldn't say that the phone address is taken" in caplog.text

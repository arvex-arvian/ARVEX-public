"""The face's port at start-up (#1097): another program on it is named, not a bare bind error. No network."""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace

import pytest

from arvex import ports
from arvex.ports import ARVEX, FOREIGN, SELF, Holder
from arvex.startup import bind
from arvex.startup.errors import StartupError

NODE = Holder(42, "node.exe", "node recv.js --port 8765", FOREIGN)
BUSY = ("Something else is using ARVEX's face address (8765): node.exe, process 42. "
        "Close it and start me again.")
PUSHED = BUSY.replace("node.exe", "a program")  # the ntfy server may be public: no program name leaves the PC
SETTINGS = SimpleNamespace(port=8765, host="127.0.0.1", ui_url="http://127.0.0.1:8765/",
                           ntfy_topic="", ntfy_url="", ntfy_token="")


class Runner:
    def __init__(self) -> None:
        self.cleaned = 0

    async def cleanup(self) -> None:
        self.cleaned += 1


@pytest.fixture
def face(monkeypatch):
    """Fake holders (one per look), a fake site that binds or fails, and the pushes sent."""
    state = SimpleNamespace(holders=[], bind_error=None, bound=0, pushes=[])
    monkeypatch.setattr(ports, "holder", lambda port: state.holders.pop(0) if state.holders else None)

    class Site:
        def __init__(self, _runner, host, port) -> None:
            assert (host, port) == ("127.0.0.1", 8765)

        async def start(self) -> None:
            if state.bind_error is not None:
                raise state.bind_error
            state.bound += 1

    async def push(_settings, text: str) -> None:
        state.pushes.append(text)

    monkeypatch.setattr(bind.web, "TCPSite", Site)
    monkeypatch.setattr(bind, "push_busy", push)
    return state


def test_a_free_port_binds_with_no_push(face):
    runner = Runner()
    asyncio.run(bind.open_face(runner, SETTINGS))
    assert (face.bound, face.pushes, runner.cleaned) == (1, [], 0)


def test_another_program_is_named_on_the_console_in_the_log_and_by_push(face, caplog):
    face.holders = [NODE]
    runner = Runner()
    with caplog.at_level(logging.ERROR, logger="arvex"), pytest.raises(StartupError) as raised:
        asyncio.run(bind.open_face(runner, SETTINGS))
    assert str(raised.value) == BUSY  # main logs it and exits 1, so run.bat pauses until a key
    assert face.pushes == [PUSHED] and "node" not in face.pushes[0]
    assert face.bound == 0 and runner.cleaned == 1
    assert "node recv.js --port 8765" in caplog.text  # the command line goes to the log only


@pytest.mark.parametrize("other", [Holder(7, "python.exe", "python -m arvex", ARVEX), None])
def test_another_arvex_or_an_unknown_holder_keeps_todays_message_and_no_push(face, other):
    face.holders = [other, other]
    face.bind_error = OSError(10048, "address in use")
    runner = Runner()
    with pytest.raises(StartupError, match="Is ARVEX already running"):
        asyncio.run(bind.open_face(runner, SETTINGS))
    assert face.pushes == [] and runner.cleaned == 1


def test_arvex_itself_on_the_port_still_tries_to_bind(face):
    face.holders = [Holder(1, "python.exe", "", SELF)]
    asyncio.run(bind.open_face(Runner(), SETTINGS))
    assert face.bound == 1 and face.pushes == []


def test_a_program_that_takes_the_port_after_the_look_is_named_too(face):
    face.holders = [None, NODE]
    face.bind_error = OSError(10048, "address in use")
    runner = Runner()
    with pytest.raises(StartupError) as raised:
        asyncio.run(bind.open_face(runner, SETTINGS))
    assert str(raised.value) == BUSY and isinstance(raised.value.__cause__, OSError)
    assert face.pushes == [PUSHED] and runner.cleaned == 1


class Ntfy:
    sent: list[str] = []
    closed = 0

    def __init__(self, topic, _url, _token, dry_run=False) -> None:
        self.configured = bool(topic)

    async def send(self, text, _urgency) -> bool:
        if text == "hang":
            await asyncio.Event().wait()
        Ntfy.sent.append(text)
        return text != "fail"

    async def close(self) -> None:
        Ntfy.closed += 1


@pytest.fixture
def ntfy(monkeypatch):
    import arvex.notify.channels as channels

    Ntfy.sent, Ntfy.closed = [], 0
    monkeypatch.setattr(channels, "NtfyChannel", Ntfy)
    monkeypatch.setattr(bind, "PUSH_TIMEOUT", 0.01)
    return Ntfy


def test_the_push_is_skipped_without_ntfy(ntfy):
    asyncio.run(bind.push_busy(SETTINGS, BUSY))
    assert ntfy.sent == [] and ntfy.closed == 1


@pytest.mark.parametrize("text, logged", [(BUSY, None), ("fail", "didn't go out"), ("hang", "no answer")])
def test_the_push_goes_out_once_and_never_holds_up_the_exit(ntfy, caplog, text, logged):
    with caplog.at_level(logging.WARNING, logger="arvex"):
        asyncio.run(bind.push_busy(SimpleNamespace(**{**vars(SETTINGS), "ntfy_topic": "t" * 30}), text))
    assert ntfy.closed == 1
    assert (logged in caplog.text) if logged else ntfy.sent == [BUSY]

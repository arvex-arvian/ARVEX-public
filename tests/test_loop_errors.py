"""#1966: a peer hanging up inside `_call_connection_lost` is DEBUG; every other loop error is logged as before."""

import asyncio
import logging
from types import SimpleNamespace
from unittest import mock

import pytest

from arvex.startup import demo
from arvex.startup.loop_errors import install_hangup_handler, is_hangup

HANGUP_MESSAGE = "Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)"


def win_error(code: int) -> OSError:
    exc = OSError(code, "connection closed")
    exc.winerror = code  # set by hand so the test runs off Windows too
    return exc


@pytest.fixture
def loop():
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


def test_a_reset_in_call_connection_lost_never_reaches_error(loop, caplog):
    install_hangup_handler(loop)
    with caplog.at_level(logging.DEBUG):
        loop.call_exception_handler({"message": HANGUP_MESSAGE, "exception": ConnectionResetError(10054, "reset")})
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert any(r.levelno == logging.DEBUG and r.name == "arvex" for r in caplog.records)


@pytest.mark.parametrize("code", [10053, 10054])
def test_a_windows_hangup_oserror_is_debug_too(code):
    assert is_hangup({"message": HANGUP_MESSAGE, "exception": win_error(code)})


def test_the_callback_name_in_the_handle_counts_as_well():
    handle = mock.Mock(__str__=lambda _self: "<Handle _ProactorBasePipeTransport._call_connection_lost(None)>")
    assert is_hangup({"message": "Exception in callback", "exception": ConnectionResetError(), "handle": handle})


@pytest.mark.parametrize("context", [
    {"message": HANGUP_MESSAGE, "exception": ValueError("bad")},
    {"message": HANGUP_MESSAGE, "exception": win_error(10060)},  # a timeout is not a hang-up
    {"message": HANGUP_MESSAGE, "exception": OSError(5, "access denied")},
    {"message": HANGUP_MESSAGE},
    {"message": "Exception in callback Something._read_ready()", "exception": ConnectionResetError()},
])
def test_other_errors_are_not_hangups(context):
    assert not is_hangup(context)


def test_a_different_exception_still_goes_to_the_default_handler(loop, caplog):
    install_hangup_handler(loop)
    context = {"message": HANGUP_MESSAGE, "exception": ValueError("bad")}
    with mock.patch.object(loop, "default_exception_handler") as default:
        loop.call_exception_handler(context)
    default.assert_called_once_with(context)


def test_a_different_exception_is_still_logged_at_error(loop, caplog):
    install_hangup_handler(loop)
    with caplog.at_level(logging.DEBUG):
        loop.call_exception_handler({"message": "Exception in callback x()", "exception": ValueError("bad")})
    assert [r for r in caplog.records if r.levelno == logging.ERROR and r.name == "asyncio"]


def test_a_handler_set_before_keeps_getting_other_errors(loop):
    earlier = mock.Mock()
    loop.set_exception_handler(earlier)
    install_hangup_handler(loop)
    hangup = {"message": HANGUP_MESSAGE, "exception": ConnectionResetError()}
    other = {"message": "Exception in callback x()", "exception": ValueError("bad")}
    loop.call_exception_handler(hangup)
    loop.call_exception_handler(other)
    earlier.assert_called_once_with(loop, other)


async def test_serve_demo_installs_the_handler(monkeypatch):
    runner = mock.Mock(setup=mock.AsyncMock(), cleanup=mock.AsyncMock())
    monkeypatch.setattr(demo.web, "AppRunner", lambda _app: runner)
    monkeypatch.setattr(demo, "create_app", lambda *_a, **_k: object())
    monkeypatch.setattr(demo, "open_face", mock.AsyncMock())
    monkeypatch.setattr(demo, "build_screens", lambda _s: mock.Mock())
    settings = SimpleNamespace(ui_url="http://127.0.0.1:1", face="x", open_browser=False)
    loop = asyncio.get_running_loop()
    before = loop.get_exception_handler()
    task = asyncio.create_task(demo.serve_demo(settings, SimpleNamespace(no_browser=True)))
    try:
        await asyncio.wait_for(asyncio.shield(_wait_for_setup(runner)), 5)
        assert loop.get_exception_handler() is not before
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        loop.set_exception_handler(before)


async def _wait_for_setup(runner) -> None:
    while not runner.setup.await_count:
        await asyncio.sleep(0)


async def test_serve_installs_the_handler_first(monkeypatch, caplog):
    """#2207: the real voice path installs it too, before anything else, so a closed face tab is never an ERROR."""
    from arvex.startup import serving

    class Stop(Exception):
        pass

    def stop_here(*_a, **_k):
        raise Stop  # serve() goes no further than its first step after the handler

    monkeypatch.setattr(serving, "UIHub", stop_here)
    loop = asyncio.get_running_loop()
    before = loop.get_exception_handler()
    try:
        with pytest.raises(Stop):
            await serving.serve(SimpleNamespace(), SimpleNamespace(no_mic=True, no_wake=True))
        handler = loop.get_exception_handler()
        assert handler is not None and handler is not before
        caplog.set_level(logging.DEBUG, "asyncio")
        handler(loop, {"message": HANGUP_MESSAGE, "exception": win_error(10054)})
        assert not [r for r in caplog.records if r.levelno >= logging.ERROR]  # a hang-up is DEBUG, not ERROR
    finally:
        loop.set_exception_handler(before)

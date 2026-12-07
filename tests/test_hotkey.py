import asyncio
import sys
import types

from arvex.hotkey import register_hotkey


async def test_hotkey_calls_back_on_the_event_loop(monkeypatch):
    registered = {}
    removed = []

    def add_hotkey(combo, handler, suppress=False):
        registered[combo] = handler
        return "handle"

    keyboard = types.SimpleNamespace(add_hotkey=add_hotkey, remove_hotkey=removed.append)
    monkeypatch.setitem(sys.modules, "keyboard", keyboard)

    pressed = asyncio.Event()
    unregister = register_hotkey("ctrl+alt+a", pressed.set, asyncio.get_running_loop())
    registered["ctrl+alt+a"]()  # simulate the keyboard thread firing
    await asyncio.wait_for(pressed.wait(), 1)
    unregister()
    assert removed == ["handle"]


async def test_hotkey_failure_is_not_fatal(monkeypatch):
    def add_hotkey(*args, **kwargs):
        raise ImportError("You must be root to use this library on linux.")

    monkeypatch.setitem(sys.modules, "keyboard", types.SimpleNamespace(add_hotkey=add_hotkey))
    assert register_hotkey("ctrl+alt+a", lambda: None, asyncio.get_running_loop()) is None


async def test_empty_hotkey_is_disabled():
    assert register_hotkey("", lambda: None, asyncio.get_running_loop()) is None

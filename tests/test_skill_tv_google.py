"""The Hisense through a Google TV Streamer (#1015): a fake remote or a fake package, so no network and no pairing."""

import asyncio
import sys
import threading
import time
import types

import pytest

from arvex.actionlog import ActionLog
from arvex.skills import tv
from arvex.skills._tv_base import NO_ANSWER, NO_VOLUME, NOT_SET, USE_REMOTE, NotConfiguredAdapter, TvUnavailable
from arvex.skills._tv_google import (
    CERT,
    LINKS,
    NEEDS_PACKAGE,
    NOT_PAIRED,
    AndroidTvRemote,
    GoogleTvAdapter,
    State,
    main,
)
from arvex.skills.tv import TvSkill, make_adapter, tv_command
from arvex.tools.policy import ToolPolicy

from .test_skill_tv import FakeTv, call, skill_ctx, tools_of


class FakeRemote:
    """Keeps playing/paused like a real player, so a toggle would show up as the wrong state."""

    def __init__(self, on=True, level=30, muted=False):
        self.on, self.level, self.muted, self.playing = on, level, muted, True
        self.keys, self.opened, self.presses = [], [], 0

    def press(self, plan):
        self.presses += 1
        state = State(self.on, self.level, self.muted)
        for code in plan(state):
            self.keys.append(code)
            if code == "POWER":
                self.on = not self.on
            elif code == "MEDIA_PLAY_PAUSE":
                self.playing = not self.playing
            elif code in ("MEDIA_PLAY", "MEDIA_PAUSE"):
                self.playing = code == "MEDIA_PLAY"
            elif code in ("VOLUME_UP", "VOLUME_DOWN"):
                self.level += 2 if code == "VOLUME_UP" else -2
        return state

    def open(self, link):
        self.opened.append(link)


async def test_off_pause_play_and_apps_go_through_the_streamer():
    remote = FakeRemote()
    skill, tools = tools_of(GoogleTvAdapter(remote))
    assert (await call(tools, "tv_power", action="pause")).text == "Paused."
    assert (await call(tools, "tv_power", action="play")).text == "Playing."
    assert (await call(tools, "tv_app", app="youtube")).text == "Opening YouTube on the TV."
    assert (await call(tools, "tv_power", action="off")).text == "Turning the TV off."
    assert remote.keys == ["MEDIA_PAUSE", "MEDIA_PLAY", "POWER"] and remote.opened == [LINKS["YouTube"]]
    assert (await call(tools, "tv_power", action="off")).ok and remote.keys[-1] == "POWER"  # already off: no key
    assert remote.keys.count("POWER") == 1
    await call(tools, "tv_power", action="on")
    assert remote.on and remote.keys.count("POWER") == 2


async def test_pause_twice_stays_paused_and_play_twice_stays_playing():
    remote = FakeRemote()
    _, tools = tools_of(GoogleTvAdapter(remote))
    for _ in range(2):
        assert (await call(tools, "tv_power", action="pause")).text == "Paused."
        assert not remote.playing
    assert "MEDIA_PLAY" not in remote.keys and "MEDIA_PLAY_PAUSE" not in remote.keys
    for _ in range(2):
        await call(tools, "tv_power", action="play")
        assert remote.playing


async def test_volume_by_steps_over_one_connection_and_mute_only_when_needed():
    remote = FakeRemote(level=30)
    _, tools = tools_of(GoogleTvAdapter(remote))
    assert (await call(tools, "tv_volume", action="set", percent=60)).text == "TV volume sixty."
    assert remote.keys == ["VOLUME_UP"] * 15 and remote.presses == 1  # the read and all keys on one connection
    remote.keys.clear()
    adapter = GoogleTvAdapter(remote)
    adapter.set_volume(0)
    assert remote.keys == ["VOLUME_DOWN"] * 30
    remote.keys.clear()
    adapter.set_mute(False)
    assert remote.keys == []  # already unmuted
    adapter.set_mute(True)
    assert remote.keys == ["VOLUME_MUTE"]


async def test_volume_steps_and_a_set_without_a_level_on_one_connection_each():
    remote = FakeRemote(level=30)
    _, tools = tools_of(GoogleTvAdapter(remote))
    assert (await call(tools, "tv_volume", action="down", percent=10)).text == "TV volume twenty."
    assert remote.keys == ["VOLUME_DOWN"] * 5 and remote.presses == 1
    result = await call(tools, "tv_volume", action="set")
    assert (result.text, result.ok) == ("What level should the TV volume be?", False)
    assert remote.keys == ["VOLUME_DOWN"] * 5 and remote.presses == 2  # read only, no key


async def test_a_streamer_that_hides_its_volume_says_so_and_sends_nothing():
    remote = FakeRemote(level=None)
    _, tools = tools_of(GoogleTvAdapter(remote))
    result = await call(tools, "tv_volume", action="up")
    assert (result.text, result.ok) == (NO_VOLUME, False)
    with pytest.raises(TvUnavailable):
        GoogleTvAdapter(remote).set_volume(50)
    assert remote.keys == []


async def test_a_hanging_streamer_answers_in_time_and_the_next_command_does_not_overlap(monkeypatch):
    monkeypatch.setattr(tv, "CALL_TIMEOUT", 0.1)
    release, calls = threading.Event(), []

    class Hanging(FakeRemote):
        def press(self, plan):
            calls.append(plan)
            release.wait(5)
            return super().press(plan)

    _, tools = tools_of(GoogleTvAdapter(Hanging()))
    try:
        started = time.monotonic()
        for _ in range(2):
            result = await call(tools, "tv_power", action="pause")
            assert (result.text, result.ok) == (NO_ANSWER, False)
        assert time.monotonic() - started < 1.0
        await asyncio.sleep(0.15)  # the second call's thread gave up on the lock, it never reached the Streamer
        assert len(calls) == 1
    finally:
        release.set()


async def test_the_voice_path_turns_the_tv_off_through_the_gate(tmp_path):
    remote = FakeRemote()
    skill, _ = tools_of(GoogleTvAdapter(remote))
    path = tmp_path / "actions.jsonl"
    said = await skill.run(skill_ctx(ToolPolicy(actions=ActionLog(path))), tv_command("turn off the TV"))
    assert said == "Turning the TV off." and remote.keys == ["POWER"] and path.exists()


async def test_without_the_streamer_off_and_pause_still_say_use_the_remote(tmp_path):
    fake = FakeTv()
    skill, _ = tools_of(fake)
    path = tmp_path / "actions.jsonl"
    for said in ("turn off the TV", "pause the TV"):
        assert await skill.run(skill_ctx(ToolPolicy(actions=ActionLog(path))), tv_command(said)) == USE_REMOTE
    assert fake.calls == [] and not path.exists()


async def test_with_no_tv_set_off_and_pause_say_so():
    _, tools = tools_of(NotConfiguredAdapter())
    for action in ("off", "pause", "play"):
        assert (await call(tools, "tv_power", action=action)).text == NOT_SET


def test_the_setting_picks_the_streamer_only_on_the_home_network(tmp_path):
    adapter = make_adapter("192.168.1.50", "", "googletv", tmp_path)
    assert isinstance(adapter, GoogleTvAdapter) and adapter.remote.cert.parent == tmp_path
    assert not isinstance(make_adapter("8.8.8.8", "", "googletv"), GoogleTvAdapter)
    assert not isinstance(make_adapter("192.168.1.50", ""), GoogleTvAdapter)
    assert TvSkill  # the skill itself is unchanged for the Hisense on its own


def test_the_skill_reads_the_pairing_from_the_data_folder_next_to_the_database(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_TV_HOST", "192.168.1.50")
    monkeypatch.setenv("ARVEX_TV_KIND", "googletv")
    skill = TvSkill()
    skill.setup(types.SimpleNamespace(settings=types.SimpleNamespace(db_path=tmp_path / "db" / "arvex.db")))
    assert skill.adapter.remote.cert == tmp_path / "db" / CERT


def test_pairing_refuses_an_address_off_the_home_network(capsys):
    for host in ("8.8.8.8", "127.0.0.1", "tv.example.com"):
        assert main(["pair", host]) == 2
    assert main([]) == 2
    assert "home network" in capsys.readouterr().out


# --- the real remote, over a fake androidtvremote2 ------------------------------------------


class CannotConnect(Exception):
    pass


class ConnectionClosed(Exception):
    pass


class InvalidAuth(Exception):
    pass


def fake_library(monkeypatch, connect=None, info=None):
    """A stand-in androidtvremote2: records connections and keys; `connect` replaces async_connect."""
    seen = {"connects": 0, "keys": [], "disconnects": 0}

    class FakeAndroidTVRemote:
        def __init__(self, name, cert, key, host):
            self.is_on, self.volume_info = True, info

        async def async_connect(self):
            seen["connects"] += 1
            if connect is not None:
                await connect()

        def send_key_command(self, code):
            seen["keys"].append(code)

        def send_launch_app_command(self, link):
            seen["keys"].append(link)

        def disconnect(self):
            seen["disconnects"] += 1

    lib = types.ModuleType("androidtvremote2")
    lib.AndroidTVRemote, lib.CannotConnect, lib.ConnectionClosed, lib.InvalidAuth = (
        FakeAndroidTVRemote, CannotConnect, ConnectionClosed, InvalidAuth)
    monkeypatch.setitem(sys.modules, "androidtvremote2", lib)
    return seen


def paired(tmp_path):
    (tmp_path / CERT).write_text("cert")
    return GoogleTvAdapter(AndroidTvRemote(tv.lan_host("192.168.1.50"), tmp_path))


def test_volume_goes_over_one_connection_to_the_real_remote(tmp_path, monkeypatch):
    seen = fake_library(monkeypatch, info={"level": 15, "max": 50, "muted": False})
    adapter = paired(tmp_path)
    assert adapter.volume() == (30, False)
    adapter.set_volume(60)
    assert seen["keys"] == ["VOLUME_UP"] * 15 and seen["connects"] == 2 and seen["disconnects"] == 2


async def test_the_volume_tool_uses_one_connection_to_the_real_remote(tmp_path, monkeypatch):
    seen = fake_library(monkeypatch, info={"level": 15, "max": 50, "muted": False})
    _, tools = tools_of(paired(tmp_path))
    assert (await call(tools, "tv_volume", action="set", percent=60)).text == "TV volume sixty."
    assert seen["keys"] == ["VOLUME_UP"] * 15 and seen["connects"] == 1 and seen["disconnects"] == 1


@pytest.mark.parametrize(("error", "said"), [
    (CannotConnect, NO_ANSWER), (ConnectionClosed, NO_ANSWER), (OSError, NO_ANSWER), (InvalidAuth, NOT_PAIRED)])
async def test_library_errors_become_plain_answers(tmp_path, monkeypatch, error, said):
    async def fail():
        raise error()

    seen = fake_library(monkeypatch, connect=fail)
    _, tools = tools_of(paired(tmp_path))
    result = await call(tools, "tv_power", action="pause")
    assert (result.text, result.ok) == (said, False) and seen["keys"] == []


async def test_a_connect_that_hangs_ends_within_the_time_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(tv, "CALL_TIMEOUT", 0.1)
    fake_library(monkeypatch, connect=lambda: asyncio.sleep(10))
    adapter = paired(tmp_path)
    started = time.monotonic()
    with pytest.raises(TvUnavailable, match=NO_ANSWER):
        await asyncio.to_thread(adapter.pause)  # the worker thread itself gives up, not only the tool
    assert time.monotonic() - started < 1.0


async def test_not_paired_or_no_package_says_what_to_do(tmp_path, monkeypatch):
    fake_library(monkeypatch)
    _, tools = tools_of(GoogleTvAdapter(AndroidTvRemote(tv.lan_host("192.168.1.50"), tmp_path)))
    assert (await call(tools, "tv_power", action="off")).text == NOT_PAIRED
    monkeypatch.setitem(sys.modules, "androidtvremote2", None)  # import fails
    _, tools = tools_of(paired(tmp_path))
    assert (await call(tools, "tv_power", action="off")).text == NEEDS_PACKAGE

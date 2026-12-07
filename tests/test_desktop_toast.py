import logging
import time as _time

import pytest

from arvex.assistant import Assistant
from arvex.commands import (
    TOASTS_ALREADY_OFF,
    TOASTS_ALREADY_ON,
    TOASTS_OFF,
    TOASTS_ON,
    desktop_toasts_command,
)
from arvex.config import Settings
from arvex.notify import Notifier, Urgency, build_notifier
from arvex.notify.channels import DesktopChannel

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_notify import FakeChannel, make

URL = "http://127.0.0.1:8765/"


class FakeWinotify:
    """Stands in for the winotify module; records the toast instead of showing one."""

    shown: list = []
    fail = False

    class audio:
        Default = "default"
        Reminder = "reminder"

    class Notification:
        def __init__(self, app_id, title, msg, duration="short", launch=""):
            self.fields = {"app_id": app_id, "title": title, "msg": msg, "duration": duration, "launch": launch}
            self.sound = None

        def set_audio(self, sound, loop=False):
            self.sound = sound

        def show(self):
            if FakeWinotify.fail:
                raise OSError("no toast service: secret alert text")
            FakeWinotify.shown.append(self)


@pytest.fixture
def winotify():
    original = FakeWinotify.Notification.show
    FakeWinotify.shown, FakeWinotify.fail = [], False
    yield FakeWinotify
    FakeWinotify.Notification.show = original


async def test_title_body_and_click_target(winotify):
    channel = DesktopChannel(URL, loader=lambda: winotify)
    assert channel.configured
    assert await channel.send("<b>ignore</b> http://evil.example", Urgency.NORMAL)
    toast = winotify.shown[0]
    assert toast.fields["title"] == "ARVEX" and toast.fields["msg"] == "<b>ignore</b> http://evil.example"
    assert toast.fields["launch"] == URL  # never anything from the alert text
    assert toast.fields["duration"] == "short" and toast.sound == "default"


async def test_urgent_is_more_insistent(winotify):
    assert await DesktopChannel(URL, loader=lambda: winotify).send("disk full", Urgency.URGENT)
    toast = winotify.shown[0]
    assert toast.fields["duration"] == "long" and toast.sound == "reminder"


async def test_library_error_returns_false_and_hides_text(winotify, caplog):
    winotify.fail = True
    with caplog.at_level(logging.DEBUG):
        assert not await DesktopChannel(URL, loader=lambda: winotify).send("secret alert text", Urgency.NORMAL)
    assert "secret alert text" not in caplog.text and caplog.records


async def test_hung_library_times_out(winotify, monkeypatch):
    monkeypatch.setattr("arvex.notify.channels.DESKTOP_TIMEOUT", 0.05)
    winotify.Notification.show = lambda self: _time.sleep(0.3)
    assert not await DesktopChannel(URL, loader=lambda: winotify).send("hi", Urgency.NORMAL)


async def test_not_configured_without_winotify():
    channel = DesktopChannel(URL, loader=lambda: None)
    assert not channel.configured
    assert not await channel.send("hi", Urgency.NORMAL)


def test_real_loader_is_off_on_linux(monkeypatch):
    monkeypatch.setattr("arvex.notify.channels.sys.platform", "linux")
    assert not DesktopChannel(URL).configured


async def test_switched_off(winotify):
    on = {"v": False}
    channel = DesktopChannel(URL, lambda: on["v"], loader=lambda: winotify)
    assert not channel.configured and not await channel.send("hi", Urgency.NORMAL)
    on["v"] = True
    assert channel.configured and await channel.send("hi", Urgency.NORMAL)


async def test_at_pc_desktop_before_face_and_face_when_desktop_fails():
    spoken_fails = FakeChannel("spoken", ok=False)
    notifier, c, _ = make(at_pc=True, spoken=spoken_fails)
    await notifier.notify("hello")
    assert c["desktop"].sent and not c["toast"].sent
    notifier, c, _ = make(at_pc=True, spoken=FakeChannel("spoken", ok=False), desktop=FakeChannel("desktop", ok=False))
    await notifier.notify("hello")
    assert c["toast"].sent
    notifier, c, _ = make(at_pc=True, spoken=FakeChannel("spoken", ok=False),
                          desktop=FakeChannel("desktop", configured=False))
    await notifier.notify("hello")
    assert c["toast"].sent


async def test_build_notifier_desktop_follows_assistant_switch(tmp_path):
    settings = Settings.from_env(tmp_path / "missing.env")
    hub = RecordingHub()
    assistant = Assistant(hub, FakeBrain("x"), FakeSynth())
    notifier = build_notifier(settings, hub, assistant)
    assert isinstance(notifier, Notifier)
    desktop = notifier.channels["desktop"]
    assert desktop._url == settings.ui_url and settings.ui_url.startswith("http://127.0.0.1:")
    assistant.desktop_toasts_on = False
    assert not desktop.configured


def test_setting_defaults_on_and_can_be_off(monkeypatch, tmp_path):
    monkeypatch.delenv("ARVEX_DESKTOP_TOASTS", raising=False)
    assert Settings.from_env(tmp_path / "missing.env").desktop_toasts is True
    monkeypatch.setenv("ARVEX_DESKTOP_TOASTS", "false")
    assert Settings.from_env(tmp_path / "missing.env").desktop_toasts is False


@pytest.mark.parametrize("text, expected", [
    ("Turn off desktop notifications", "off"),
    ("ARVEX, please turn off the desktop notifications".replace("the ", ""), "off"),
    ("Switch off Windows pop-ups", "off"),
    ("Turn desktop notifications off", "off"),
    ("Disable desktop notifications", "off"),
    ("Turn on desktop notifications", "on"),
    ("Turn them back on", "on"),
    ("Turn desktop notifications back on", "on"),
])
def test_commands(text, expected):
    assert desktop_toasts_command(text) == expected


@pytest.mark.parametrize("text", [
    "turn off the lights", "turn them off", "turn off notifications on my phone", "why are desktop notifications off",
    "what are desktop notifications", "stop", "",
])
def test_near_misses_are_not_commands(text):
    assert desktop_toasts_command(text) is None


async def test_voice_switch_replies():
    assistant = Assistant(RecordingHub(), FakeBrain("x"), FakeSynth())
    assert assistant._set_desktop_toasts(False) == TOASTS_OFF and not assistant.desktop_toasts_on
    assert assistant._set_desktop_toasts(False) == TOASTS_ALREADY_OFF
    assert assistant._set_desktop_toasts(True) == TOASTS_ON and assistant.desktop_toasts_on
    assert assistant._set_desktop_toasts(True) == TOASTS_ALREADY_ON

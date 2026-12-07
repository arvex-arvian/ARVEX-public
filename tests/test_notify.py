import asyncio
import logging
from datetime import datetime, time

import pytest

from arvex.assistant import Assistant
from arvex.config import Settings
from arvex.notify import Notifier, Urgency, build_notifier, parse_quiet_hours
from arvex.notify.channels import NtfyChannel, TelegramChannel, ToastChannel
from arvex.notify.policy import RateLimiter, choose_channels, in_quiet_hours

from .fakes import FakeBrain, FakeSynth, RecordingHub


class FakeChannel:
    def __init__(self, name, ok=True, configured=True):
        self.name, self.ok, self.configured, self.sent = name, ok, configured, []

    async def send(self, text, urgency):
        self.sent.append((text, urgency))
        return self.ok


class Clock:
    def __init__(self, hour=12, minute=0):
        self.now = 0.0
        self.hour, self.minute = hour, minute

    def mono(self):
        return self.now

    def wall(self):
        return datetime(2026, 1, 1, self.hour, self.minute)


def make(at_pc=False, quiet=None, clock=None, **channels):
    clock = clock or Clock()
    chans = {n: FakeChannel(n) for n in ("spoken", "desktop", "toast", "telegram", "ntfy")}
    chans.update(channels)
    notifier = Notifier(list(chans.values()), quiet, lambda: 10.0 if at_pc else 9999.0,
                        clock=clock.mono, wall_clock=clock.wall)
    return notifier, chans, clock


def test_parse_quiet_hours():
    assert parse_quiet_hours("22:00-07:00") == (time(22), time(7))
    assert parse_quiet_hours(" 9:30 - 10:15 ") == (time(9, 30), time(10, 15))
    assert parse_quiet_hours("") is None
    warnings = []
    for bad in ("nonsense", "25:00-07:00", "22:00-22:00", "22:00"):
        assert parse_quiet_hours(bad, warn=warnings.append) is None
    assert len(warnings) == 4


def test_quiet_hours_wrap_midnight():
    window = (time(22), time(7))
    assert in_quiet_hours(time(23, 0), window)
    assert in_quiet_hours(time(2, 0), window)
    assert not in_quiet_hours(time(7, 0), window)
    assert not in_quiet_hours(time(12, 0), window)
    assert not in_quiet_hours(time(12, 0), None)
    assert in_quiet_hours(time(13), (time(12), time(14)))


def test_channel_table():
    assert choose_channels(True, Urgency.NORMAL) == ["spoken", "desktop", "toast"]
    assert choose_channels(True, Urgency.URGENT) == ["spoken", "desktop", "toast"]
    assert choose_channels(False, Urgency.NORMAL) == ["telegram"]
    assert choose_channels(False, Urgency.URGENT) == ["ntfy", "telegram"]


def test_rate_limiter_rolls():
    clock = Clock()
    limiter = RateLimiter(2, clock=clock.mono)
    assert limiter.allow() and limiter.allow() and not limiter.allow()
    clock.now = 3601
    assert limiter.allow()


async def test_at_pc_speaks_only():
    notifier, c, _ = make(at_pc=True)
    await notifier.notify("hello")
    assert [t for t, _ in c["spoken"].sent] == ["hello"]
    assert not c["toast"].sent and not c["telegram"].sent


async def test_desktop_toast_when_speech_fails():
    notifier, c, _ = make(at_pc=True, spoken=FakeChannel("spoken", ok=False))
    await notifier.notify("hello")
    assert c["desktop"].sent and not c["toast"].sent


async def test_never_heard_counts_as_away():
    notifier = Notifier([FakeChannel("telegram")], presence=lambda: None)
    await notifier.notify("x")
    assert notifier.channels["telegram"].sent


async def test_away_normal_goes_to_telegram():
    notifier, c, _ = make()
    await notifier.notify("job done")
    assert c["telegram"].sent and not c["ntfy"].sent and not c["spoken"].sent


async def test_away_urgent_goes_to_ntfy_and_telegram():
    notifier, c, _ = make()
    await notifier.notify("disk full", Urgency.URGENT)
    assert c["ntfy"].sent and c["telegram"].sent


async def test_failing_and_unconfigured_channels_are_skipped():
    notifier, c, _ = make(ntfy=FakeChannel("ntfy", ok=False), telegram=FakeChannel("telegram", configured=False))
    await notifier.notify("x", Urgency.URGENT)  # must not raise
    assert c["ntfy"].sent and not c["telegram"].sent


async def test_channel_that_raises_does_not_propagate():
    class Boom(FakeChannel):
        async def send(self, text, urgency):
            raise RuntimeError("boom")

    notifier, _, _ = make(telegram=Boom("telegram"))
    await notifier.notify("x")


async def test_quiet_hours_hold_then_release_as_digest():
    clock = Clock(hour=23)
    notifier, c, _ = make(quiet=(time(22), time(7)), clock=clock)
    await notifier.notify("one")
    await notifier.notify("two")
    await notifier.notify("alarm", Urgency.URGENT)
    assert [t for t, _ in c["ntfy"].sent] == ["alarm"]  # urgent goes at once
    assert len(notifier.held) == 2
    await notifier.release_held()  # still quiet
    assert len(notifier.held) == 2
    clock.hour = 7
    before = len(c["telegram"].sent)
    await notifier.release_held()
    digest = c["telegram"].sent[before:]
    assert len(digest) == 1 and digest[0][0] == "2 held alerts: one; two"
    assert not notifier.held


async def test_send_to_held_in_quiet_hours_goes_only_to_its_channel():
    clock = Clock(hour=23)
    notifier, c, _ = make(at_pc=True, quiet=(time(22), time(7)), clock=clock)
    assert await notifier.send_to("telegram", "door code") == "held"
    assert not notifier.held  # never joins the spoken digest queue
    clock.hour = 7
    await notifier.release_held()
    assert [t for t, _ in c["telegram"].sent] == ["door code"]
    assert not c["spoken"].sent and not c["toast"].sent and not c["desktop"].sent
    assert not notifier.held_to


async def test_held_message_over_the_hourly_limit_is_kept_for_later():
    clock = Clock(hour=23)
    notifier, c, _ = make(at_pc=True, quiet=(time(22), time(7)), clock=clock)
    assert await notifier.send_to("telegram", "door code") == "held"
    clock.hour = 7
    for _ in range(10):
        notifier._limits["telegram"].record()
    await notifier.release_held()
    assert not c["telegram"].sent
    assert list(notifier.held_to) == [("telegram", "door code")]  # not lost


async def test_held_message_that_fails_to_send_is_kept_for_later():
    clock = Clock(hour=23)
    notifier, c, _ = make(at_pc=True, quiet=(time(22), time(7)), clock=clock)
    await notifier.send_to("telegram", "door code")
    clock.hour = 7
    c["telegram"].ok = False
    await notifier.release_held()
    assert list(notifier.held_to) == [("telegram", "door code")]


async def test_held_to_queue_is_capped(caplog):
    notifier, _, _ = make(quiet=(time(22), time(7)), clock=Clock(hour=23))
    with caplog.at_level(logging.WARNING):
        for i in range(25):
            await notifier.send_to("telegram", f"m{i}")
    assert len(notifier.held_to) == 20 and notifier.held_to[0] == ("telegram", "m5")
    assert any("dropped the oldest" in r.message for r in caplog.records)


async def test_held_queue_is_capped():
    notifier, _, _ = make(quiet=(time(22), time(7)), clock=Clock(hour=23))
    for i in range(25):
        await notifier.notify(f"m{i}")
    assert len(notifier.held) == 20 and notifier.held[0] == "m5"


async def test_telegram_limit_per_hour(caplog):
    notifier, c, clock = make()
    with caplog.at_level(logging.WARNING):
        for _ in range(12):
            await notifier.notify("spam")
    assert len(c["telegram"].sent) == 10
    assert sum("limit reached" in r.message for r in caplog.records) == 1
    clock.now = 3601
    await notifier.notify("later")
    assert len(c["telegram"].sent) == 11


async def test_urgent_limit_per_hour():
    notifier, c, _ = make()
    for _ in range(5):
        await notifier.notify("fire", Urgency.URGENT)
    assert len(c["ntfy"].sent) == 3


async def test_long_text_is_cut():
    notifier, c, _ = make()
    await notifier.notify("x" * 2000)
    assert len(c["telegram"].sent[0][0]) == 500


class FakeResponse:
    def __init__(self, status, body=""):
        self.status, self.body = status, body

    async def text(self):
        return self.body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class FakeSession:
    closed = False

    def __init__(self, status=200, error=None, body=""):
        self.status, self.error, self.body, self.calls, self.gets = status, error, body, [], []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if self.error:
            raise self.error
        return FakeResponse(self.status)

    def get(self, url, **kwargs):
        self.gets.append((url, kwargs))
        if self.error:
            raise self.error
        return FakeResponse(self.status, self.body)

    async def close(self):
        self.closed = True


async def test_telegram_request_shape():
    session = FakeSession()
    channel = TelegramChannel("TOKEN123", "42", lambda: session)
    assert await channel.send("hi", Urgency.NORMAL)
    url, kwargs = session.calls[0]
    assert url == "https://api.telegram.org/botTOKEN123/sendMessage"
    assert kwargs["json"] == {"chat_id": "42", "text": "hi"}
    assert not TelegramChannel("", "42").configured and not TelegramChannel("t", "").configured


async def test_ntfy_request_shape():
    session = FakeSession()
    channel = NtfyChannel("secret-topic", "", session_factory=lambda: session)
    assert await channel.send("fire", Urgency.URGENT)
    url, kwargs = session.calls[0]
    assert url == "https://ntfy.sh/secret-topic"
    assert kwargs["headers"]["Priority"] == "urgent" and kwargs["data"] == b"fire"
    assert not NtfyChannel("").configured


@pytest.mark.parametrize("session", [FakeSession(status=401),
                                     FakeSession(error=RuntimeError("https://x/botTOKEN123/secret-topic"))])
async def test_failures_never_log_secrets(session, caplog):
    with caplog.at_level(logging.DEBUG):
        assert not await TelegramChannel("TOKEN123", "42", lambda: session).send("hi", Urgency.NORMAL)
        assert not await NtfyChannel("secret-topic", "", session_factory=lambda: session).send("hi", Urgency.URGENT)
    assert "TOKEN123" not in caplog.text and "secret-topic" not in caplog.text
    assert caplog.records


async def test_toast_uses_face_messages():
    hub = RecordingHub()
    assert await ToastChannel(hub).send("heads up", Urgency.NORMAL)
    assert hub.of_type("transcript")[0]["text"] == "heads up"
    hub.clients.clear()
    assert not await ToastChannel(hub).send("heads up", Urgency.NORMAL)


def test_settings_defaults_and_secrets_hidden(monkeypatch, tmp_path):
    for key in ("ARVEX_QUIET_HOURS", "ARVEX_PRESENCE_MINUTES", "TELEGRAM_BOT_TOKEN", "ARVEX_NTFY_TOPIC"):
        monkeypatch.delenv(key, raising=False)
    settings = Settings.from_env(tmp_path / "missing.env")
    assert settings.quiet_hours == "" and settings.presence_minutes == 5.0
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "TOKEN123")
    monkeypatch.setenv("ARVEX_NTFY_TOPIC", "secret-topic")
    text = repr(Settings.from_env(tmp_path / "missing.env"))
    assert "TOKEN123" not in text and "secret-topic" not in text


async def test_assistant_presence_and_say():
    hub, synth = RecordingHub(), FakeSynth()
    assistant = Assistant(hub, FakeBrain("Fine."), synth, follow_up_seconds=0)
    assert assistant.seconds_since_heard() is None
    task = asyncio.create_task(assistant.run())
    try:
        assistant.ask("hello")
        for _ in range(300):
            if assistant.seconds_since_heard() is not None and hub.states()[-1:] == ["idle"] and len(hub.states()) > 1:
                break
            await asyncio.sleep(0.01)
        assert assistant.seconds_since_heard() < 5
        assert await assistant.say("Build finished.")
        assert "Build finished." in synth.texts
        hub.clients.clear()
        assert not await assistant.say("nobody home")
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_build_notifier_wires_assistant(tmp_path, monkeypatch):
    monkeypatch.setenv("ARVEX_QUIET_HOURS", "22:00-07:00")
    settings = Settings.from_env(tmp_path / "missing.env")
    hub = RecordingHub()
    notifier = build_notifier(settings, hub, Assistant(hub, FakeBrain("x"), FakeSynth()))
    assert notifier.quiet_hours == (time(22), time(7))
    assert set(notifier.channels) == {"face", "spoken", "desktop", "toast", "telegram", "ntfy", "push"}
    assert not notifier.channels["face"].configured  # no TV set
    board = notifier.channels["face"].board
    assert board.cancel_urgent is not None and board.on_face_message in hub._handlers
    assert not notifier.channels["telegram"].configured
    assert not notifier.channels["push"].configured  # no phone has alerts on: the order is as before


async def test_at_pc_falls_back_to_phone_when_pc_channels_fail():
    notifier, c, _ = make(at_pc=True, spoken=FakeChannel("spoken", ok=False),
                          desktop=FakeChannel("desktop", ok=False), toast=FakeChannel("toast", ok=False))
    await notifier.notify("disk full", Urgency.URGENT)
    assert c["ntfy"].sent and c["telegram"].sent


async def test_failed_sends_do_not_use_up_the_hour_budget():
    notifier, c, _ = make(telegram=FakeChannel("telegram", ok=False))
    for _ in range(15):
        await notifier.notify("x")
    c["telegram"].ok = True
    await notifier.notify("real")
    assert c["telegram"].sent[-1][0] == "real"


async def test_failed_digest_is_kept_for_the_next_check():
    clock = Clock(hour=23)
    # every channel fails, including the PC fallback (#797), so the digest is really undelivered
    notifier, c, _ = make(quiet=(time(22), time(7)), clock=clock, telegram=FakeChannel("telegram", ok=False),
                          desktop=FakeChannel("desktop", ok=False), toast=FakeChannel("toast", ok=False))
    await notifier.notify("one")
    await notifier.notify("two")
    clock.hour = 8
    await notifier.release_held()
    assert list(notifier.held) == ["one", "two"]
    c["telegram"].ok = True
    await notifier.release_held()
    assert not notifier.held


def test_ntfy_rejects_plain_http_and_odd_topics():
    assert NtfyChannel("a-good_topic", "https://ntfy.example.org").configured
    assert NtfyChannel("a-good_topic", "http://localhost:8080").configured
    assert not NtfyChannel("a-good_topic", "http://ntfy.example.org").configured
    assert not NtfyChannel("a/b?c#d", "https://ntfy.sh").configured


# --- away with no working phone: the alert waits on the PC screen (#797) ---

async def test_away_no_phone_configured_falls_back_to_desktop(caplog):
    notifier, c, _ = make(telegram=FakeChannel("telegram", configured=False))
    with caplog.at_level(logging.WARNING):
        await notifier.notify("job done")
    assert [t for t, _ in c["desktop"].sent] == ["job done"]
    assert not c["toast"].sent and not c["spoken"].sent
    assert not any("No channel delivered" in r.message for r in caplog.records)


async def test_away_telegram_fails_falls_back_to_desktop_once():
    notifier, c, _ = make(telegram=FakeChannel("telegram", ok=False))
    await notifier.notify("job done")
    assert len(c["telegram"].sent) == 1 and len(c["desktop"].sent) == 1
    assert not c["toast"].sent and not c["spoken"].sent


async def test_away_desktop_fails_falls_back_to_toast():
    notifier, c, _ = make(telegram=FakeChannel("telegram", ok=False), desktop=FakeChannel("desktop", ok=False))
    await notifier.notify("job done")
    assert len(c["toast"].sent) == 1 and not c["spoken"].sent


async def test_away_everything_fails_warns_and_returns_false(caplog):
    notifier, c, _ = make(telegram=FakeChannel("telegram", ok=False), desktop=FakeChannel("desktop", ok=False),
                          toast=FakeChannel("toast", ok=False))
    with caplog.at_level(logging.WARNING):
        assert await notifier._deliver("x", Urgency.NORMAL) is False
    assert sum("No channel delivered" in r.message for r in caplog.records) == 1


async def test_away_urgent_all_phone_channels_fail_is_silent_on_pc():
    notifier, c, _ = make(ntfy=FakeChannel("ntfy", ok=False), telegram=FakeChannel("telegram", ok=False))
    await notifier.notify("disk full", Urgency.URGENT)
    assert len(c["desktop"].sent) == 1 and not c["toast"].sent and not c["spoken"].sent
    assert not notifier.urgent_active


async def test_away_working_phone_sends_nothing_to_pc():
    notifier, c, _ = make()
    await notifier.notify("job done")
    assert c["telegram"].sent
    assert not (c["desktop"].sent or c["toast"].sent or c["spoken"].sent)


async def test_away_telegram_hourly_limit_falls_back_to_pc():
    notifier, c, _ = make()
    for i in range(10):
        await notifier.notify(f"n{i}")
    await notifier.notify("eleventh")
    assert len(c["telegram"].sent) == 10
    assert [t for t, _ in c["desktop"].sent] == ["eleventh"]


async def test_quiet_hours_still_hold_without_a_phone():
    notifier, c, _ = make(quiet=(time(22), time(7)), clock=Clock(hour=23),
                          telegram=FakeChannel("telegram", configured=False))
    await notifier.notify("later")
    assert list(notifier.held) == ["later"] and not c["desktop"].sent


async def test_final_ok_nudges_have_their_own_budget_and_all_12_an_hour_arrive():
    # Away from the PC, with Telegram off: ntfy alone, whose shared limit would drop most of them.
    notifier, chans, clock = make(telegram=FakeChannel("telegram", configured=False))
    for _ in range(12):  # every 5 minutes for an hour
        await notifier.notify("One thing is waiting for your OK.", budget="oks")
        clock.now += 300
    assert len(chans["ntfy"].sent) == 12
    assert notifier._limits["ntfy"].check() and not notifier._limits["ntfy"]._hits  # the shared limit is untouched
    assert len(notifier._limits["ntfy-oks"]._hits) == 12


async def test_nudges_at_the_pc_are_spoken_and_quiet_hours_are_visible():
    notifier, chans, _ = make(at_pc=True)
    await notifier.notify("Two things are waiting for your OK.", budget="oks")
    assert chans["spoken"].sent and not chans["ntfy"].sent
    quiet, _, _ = make(quiet=(time(11), time(13)))
    assert quiet.quiet_now() and not notifier.quiet_now()


async def test_a_final_ok_nudge_goes_to_ntfy_first_then_web_push():
    """G#418 review: Dilshan wants ntfy first for the final-OK nudges; Web Push only when ntfy fails."""
    notifier, chans, _ = make(push=FakeChannel("push"))
    await notifier.notify("One thing is waiting for your OK.", budget="oks")
    assert chans["ntfy"].sent and not chans["push"].sent
    no_ntfy, chans2, _ = make(push=FakeChannel("push"), ntfy=FakeChannel("ntfy", configured=False))
    await no_ntfy.notify("One thing is waiting for your OK.", budget="oks")
    assert chans2["push"].sent and not chans2["telegram"].sent

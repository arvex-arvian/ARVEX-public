"""Urgent ntfy alerts that repeat until acknowledged (#58). Fake session, fake clock, no sleeping, no phone."""

import asyncio
import contextlib
import json
import logging
import re

import pytest

from arvex.config import Settings
from arvex.notify import Notifier, Urgency, build_notifier
from arvex.notify.channels import NtfyChannel
from arvex.notify.notifier import URGENT_MAX_SENDS, URGENT_REPEAT_SECONDS
from arvex.skills import SkillContext, discover
from arvex.skills.alerts import CANCELLED, NONE_ACTIVE, SAID, TEST_TEXT, AlertsSkill

from .fakes import FakeBrain, FakeSynth, RecordingHub
from .test_notify import Clock, FakeChannel, FakeSession

TOKEN = "tk_SECRETTOKEN123"
TOPIC = "a-long-random-topic-name"


class AckSession(FakeSession):
    """Answers ack polls with the id of the latest alert once `ack_at_poll` polls have been made."""

    def __init__(self, ack_at_poll=None, **kw):
        super().__init__(**kw)
        self.ack_at_poll = ack_at_poll

    def alert_id(self):
        actions = [kw["headers"]["Actions"] for _, kw in self.calls if "Actions" in kw["headers"]]
        return re.search(r"body=(\w+)", actions[-1]).group(1)

    def get(self, url, **kwargs):
        if self.ack_at_poll is not None and len(self.gets) + 1 >= self.ack_at_poll:
            lines = [{"event": "open"}, {"event": "message", "message": "someoldid"},
                     {"event": "message", "message": self.alert_id()}]
            self.body = "\n".join(json.dumps(x) for x in lines)
        return super().get(url, **kwargs)


class Rig:
    def __init__(self, session=None, token=TOKEN, dry_run=False, last_present=None, telegram=True):
        self.session = session or AckSession()
        self.clock = Clock()
        self.last_present = last_present  # clock time Dilshan was last at the PC, or None (away or locked)
        self.sleeps = []
        self.ntfy = NtfyChannel(TOPIC, "", token, lambda: self.session, dry_run=dry_run)
        self.telegram = FakeChannel("telegram", configured=telegram)
        self.notifier = Notifier([self.ntfy, self.telegram], presence=self.since_present,
                                 clock=self.clock.mono, wall_clock=self.clock.wall,
                                 sleep=self.sleep, epoch=lambda: 1000.0)

    def since_present(self):
        return None if self.last_present is None else self.clock.now - self.last_present

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.clock.now += seconds
        await asyncio.sleep(0)

    async def finish(self):
        task = self.notifier._urgent
        if task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def alert(self, text="CI failed on main"):
        await self.notifier.notify(text, Urgency.URGENT)
        await self.finish()


def headers(session, i=0):
    return session.calls[i][1]["headers"]


async def test_urgent_headers_and_token():
    rig = Rig()
    await rig.alert()
    h = headers(rig.session)
    assert h["Priority"] == "urgent" and h["Title"] == "ARVEX alert"
    assert h["Authorization"] == f"Bearer {TOKEN}"
    assert re.fullmatch(rf"http, Got it, https://ntfy.sh/{TOPIC}-ack, method=POST, body=[0-9a-f]{{8}}, clear=true",
                        h["Actions"])
    assert all(TOKEN not in url for url, _ in rig.session.calls + rig.session.gets)
    assert all("Authorization" not in kw["headers"] or kw["headers"]["Authorization"] == f"Bearer {TOKEN}"
               for _, kw in rig.session.gets)
    assert "Authorization" not in h["Actions"]


async def test_no_auth_header_without_token():
    rig = Rig(token="")
    await rig.alert()
    assert "Authorization" not in headers(rig.session)
    assert "Authorization" not in rig.session.gets[0][1]["headers"]


async def test_urgent_body_is_cut_short():
    rig = Rig()
    await rig.notifier.notify("x" * 450, Urgency.URGENT)
    assert len(rig.session.calls[0][1]["data"]) == 200
    rig.notifier.cancel_urgent()


async def test_five_sends_then_stop():
    rig = Rig()
    await rig.alert()
    assert len(rig.session.calls) == URGENT_MAX_SENDS == 5
    assert rig.sleeps == [URGENT_REPEAT_SECONDS] * 4 == [120.0] * 4
    assert len(rig.telegram.sent) == 1  # Telegram doesn't repeat
    assert not rig.notifier.urgent_active
    ids = {re.search(r"body=(\w+)", headers(rig.session, i)["Actions"]).group(1) for i in range(5)}
    assert len(ids) == 1


async def test_stops_on_acknowledgement():
    rig = Rig(AckSession(ack_at_poll=2))
    await rig.alert()
    assert len(rig.session.calls) == 2  # first send, one repeat, then the second poll saw the tap
    assert len(rig.session.gets) == 2
    url = rig.session.gets[0][0]
    assert url == f"https://ntfy.sh/{TOPIC}-ack/json?poll=1&since=995"


async def test_ack_for_another_alert_is_ignored():
    session = FakeSession(body=json.dumps({"event": "message", "message": "deadbeef"}))
    rig = Rig(session)
    await rig.alert()
    assert len(session.calls) == 5


async def test_stops_on_presence_since_the_alert():
    rig = Rig()
    await rig.notifier.notify("CI failed", Urgency.URGENT)
    rig.last_present = 30.0  # sat down 30 s after the alert went out
    await rig.finish()
    assert len(rig.session.calls) == 1 and not rig.session.gets


async def test_presence_from_before_the_alert_does_not_stop_it():
    rig = Rig(last_present=-200.0)  # last input 200 s before the alert: away, and not "since the alert"
    rig.notifier._presence_window = 100.0
    await rig.alert()
    assert len(rig.session.calls) == 5


async def test_locked_screen_keeps_repeating():
    rig = Rig(last_present=None)
    await rig.alert()
    assert len(rig.session.calls) == 5


async def test_stops_on_voice_command():
    rig = Rig()
    await rig.notifier.notify("CI failed", Urgency.URGENT)
    assert rig.notifier.urgent_active
    assert rig.notifier.cancel_urgent() is True
    await rig.finish()
    await asyncio.sleep(0)
    assert not rig.notifier.urgent_active and len(rig.session.calls) == 1
    assert rig.notifier.cancel_urgent() is False


async def test_repeats_count_as_one_for_the_rate_limit():
    rig = Rig()
    for _ in range(3):
        await rig.alert()
    assert len(rig.session.calls) == 15
    await rig.alert()  # the 4th alert in the hour is dropped
    assert len(rig.session.calls) == 15


async def test_new_alert_replaces_the_active_loop():
    rig = Rig()
    await rig.notifier.notify("first", Urgency.URGENT)
    first = rig.notifier._urgent
    await rig.notifier.notify("second", Urgency.URGENT)
    assert rig.notifier._urgent is not first
    await rig.finish()
    assert first.cancelled() or first.done()
    texts = [kw["data"] for _, kw in rig.session.calls]
    assert texts.count(b"first") == 1 and texts.count(b"second") == 5


async def test_rate_limited_alert_leaves_the_running_loop():
    rig = Rig()
    for _ in range(3):
        await rig.notifier.notify("a", Urgency.URGENT)
    loop = rig.notifier._urgent
    await rig.notifier.notify("fourth", Urgency.URGENT)
    assert rig.notifier._urgent is loop and rig.notifier.urgent_active
    rig.notifier.cancel_urgent()


async def test_failed_first_send_leaves_the_running_loop():
    rig = Rig()
    await rig.notifier.notify("one", Urgency.URGENT)
    loop = rig.notifier._urgent
    rig.session.error = RuntimeError("down")
    await rig.notifier.notify("two", Urgency.URGENT)
    assert rig.notifier._urgent is loop
    rig.notifier.cancel_urgent()


async def test_network_error_on_a_repeat_does_not_stop_the_rest(caplog):
    class Flaky(AckSession):
        def post(self, url, **kwargs):
            if len(self.calls) in (1, 2):  # the 2nd and 3rd sends
                self.calls.append((url, kwargs))
                raise RuntimeError(f"https://ntfy.sh/{TOPIC} {TOKEN}")
            return super().post(url, **kwargs)

    rig = Rig(Flaky())
    with caplog.at_level(logging.DEBUG):
        await rig.alert()
    assert len(rig.session.calls) == 5
    assert "RuntimeError" in caplog.text and TOKEN not in caplog.text and TOPIC not in caplog.text


async def test_poll_error_does_not_stop_the_repeats():
    rig = Rig(AckSession(error=None))
    rig.session.get = lambda url, **kw: (_ for _ in ()).throw(TimeoutError())
    await rig.alert()
    assert len(rig.session.calls) == 5


async def test_dry_run_logs_every_send_and_sends_nothing(caplog):
    rig = Rig(dry_run=True)
    with caplog.at_level(logging.INFO):
        await rig.alert()
    assert not rig.session.calls and not rig.session.gets
    lines = [r.getMessage() for r in caplog.records if "dry run" in r.getMessage()]
    assert [line.rsplit("(", 1)[1] for line in lines] == [f"{k}/5)" for k in range(1, 6)]
    assert "CI failed" not in caplog.text


async def test_token_never_in_logs_or_reprs(caplog):
    session = FakeSession(status=401)
    rig = Rig(session)
    with caplog.at_level(logging.DEBUG):
        await rig.alert()
        assert not await rig.ntfy.acknowledged("abcd1234", 0)
    assert TOKEN not in caplog.text and TOKEN not in repr(rig.ntfy.__dict__.get("_topic"))
    assert caplog.records


async def test_close_cancels_the_loop():
    rig = Rig()
    await rig.notifier.notify("x", Urgency.URGENT)
    await rig.notifier.close()
    assert not rig.notifier.urgent_active


async def test_poll_reads_only_matching_message_events():
    body = "\n".join(["not json", json.dumps({"event": "keepalive"}), json.dumps([1]),
                      json.dumps({"event": "message", "message": "abcd1234"})])
    channel = NtfyChannel(TOPIC, "", TOKEN, lambda: FakeSession(body=body))
    assert await channel.acknowledged("abcd1234", 5)
    assert not await channel.acknowledged("other", 5)
    assert not await NtfyChannel(TOPIC, "", TOKEN, lambda: FakeSession(status=500, body=body)).acknowledged(
        "abcd1234", 5)


def test_long_topic_has_no_button_and_newline_token_turns_ntfy_off(caplog):
    assert NtfyChannel("a" * 61, "").configured and not NtfyChannel("a" * 61, "").ack_ready
    assert NtfyChannel("a" * 60, "").ack_ready
    with caplog.at_level(logging.WARNING):
        assert not NtfyChannel(TOPIC, "", "abc\r\nX-Evil: 1").configured
    assert "abc" not in caplog.text


def test_settings_token_from_env_and_hidden(monkeypatch, tmp_path):
    monkeypatch.delenv("ARVEX_NTFY_TOKEN", raising=False)
    assert Settings.from_env(tmp_path / "missing.env").ntfy_token == ""
    monkeypatch.setenv("ARVEX_NTFY_TOKEN", f" {TOKEN} ")
    settings = Settings.from_env(tmp_path / "missing.env")
    assert settings.ntfy_token == TOKEN and TOKEN not in repr(settings)


async def test_build_notifier_passes_the_token(tmp_path, monkeypatch):
    from arvex.assistant import Assistant
    monkeypatch.setenv("ARVEX_NTFY_TOPIC", TOPIC)
    monkeypatch.setenv("ARVEX_NTFY_TOKEN", TOKEN)
    hub = RecordingHub()
    notifier = build_notifier(Settings.from_env(tmp_path / "missing.env"), hub,
                              Assistant(hub, FakeBrain("x"), FakeSynth()))
    assert notifier.channels["ntfy"]._token == TOKEN


# --- the voice skill ---

def skill_for(rig):
    skill = AlertsSkill()
    return skill, SkillContext(notifier=rig.notifier)


def test_skill_is_discovered_and_matches_strictly():
    assert AlertsSkill in discover()
    skill = AlertsSkill()
    for text in ("ARVEX, I've seen it", "I have seen it.", "stop the alert", "Stop the alerts please",
                 "hey arvex, cancel the alert"):
        assert skill.match(text) == "seen", text
    for text in ("send me a test alert", "ARVEX, send me a test alert please"):
        assert skill.match(text) == "test", text
    for text in ("I've seen it on the news", "stop the alert and tell me a joke", "send me a test message",
                 "what is an alert"):
        assert skill.match(text) is None, text


async def test_skill_cancels_active_repeats_and_says_so():
    rig = Rig()
    skill, ctx = skill_for(rig)
    assert await skill.run(ctx, "seen") == NONE_ACTIVE
    await rig.notifier.notify("CI failed", Urgency.URGENT)
    assert await skill.run(ctx, "seen") == CANCELLED == "Alert cancelled."
    assert not rig.notifier.urgent_active
    assert NONE_ACTIVE == "No alerts are going."


async def test_skill_test_alert_is_normal_priority():
    rig = Rig()
    skill, ctx = skill_for(rig)
    assert await skill.run(ctx, "test") == "Test alert sent."
    h = headers(rig.session)
    assert h["Priority"] == "default" and "Actions" not in h
    assert rig.session.calls[0][1]["data"] == TEST_TEXT.encode()
    assert not rig.notifier.urgent_active


async def test_skill_test_alert_when_ntfy_is_not_set_up():
    notifier = Notifier([NtfyChannel("", "")])
    skill = AlertsSkill()
    assert await skill.run(SkillContext(notifier=notifier), "test") == "ntfy isn't set up yet."
    assert await skill.run(SkillContext(notifier=None), "test") == SAID["not_configured"]


async def test_skill_test_alert_failure_and_dry_run():
    failing = Rig(FakeSession(status=500))
    skill, ctx = skill_for(failing)
    assert await skill.run(ctx, "test") == "I couldn't reach ntfy."
    dry = Rig(dry_run=True)
    skill, ctx = skill_for(dry)
    assert await skill.run(ctx, "test") == "Test alert sent."
    assert not dry.session.calls


@pytest.mark.parametrize("urgency", [Urgency.NORMAL])
async def test_normal_alerts_never_repeat(urgency):
    rig = Rig()
    await rig.notifier.notify("hello", urgency)
    assert not rig.notifier.urgent_active

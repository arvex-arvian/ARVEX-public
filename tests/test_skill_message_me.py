"""message_me: Telegram messages to Dilshan only, through the notifier (#57). No network, no phone."""

import asyncio
import logging
from datetime import datetime, time
from types import SimpleNamespace

import pytest

from arvex.notify import Notifier, Urgency
from arvex.notify.channels import NtfyChannel, TelegramChannel
from arvex.skills import SkillContext, discover, find_skill
from arvex.skills.message_me import SAID, SAID_NOTHING_TO_SEND, TEST_TEXT, MessageMeSkill, MessageMeTool
from arvex.tools import Tier, ToolContext

from .test_notify import Clock, FakeSession

TOKEN = "123456:SECRET-token-ABCDEFGHIJKLMNOPQRSTU"


class Timeout(FakeSession):
    def __init__(self):
        super().__init__(error=asyncio.TimeoutError(f"https://api.telegram.org/bot{TOKEN}/sendMessage"))


def build(session=None, token=TOKEN, chat="42", dry_run=False, clock=None):
    session = session or FakeSession()
    clock = clock or Clock()
    channel = TelegramChannel(token, chat, lambda: session, dry_run=dry_run)
    notifier = Notifier([channel], clock=clock.mono, wall_clock=clock.wall)
    ctx = SkillContext(notifier=notifier)
    skill = MessageMeSkill()
    skill.setup(ctx)
    return skill, ctx, session, notifier


def test_found_with_the_other_skills_and_the_tool_is_safe():
    assert MessageMeSkill in discover()
    skill, *_ = build()
    tool = skill.tools()[0]
    assert tool.name == "message_me" and tool.tier is Tier.SAFE


@pytest.mark.parametrize("text,expected", [
    ("message me: pick up the parcel", "pick up the parcel"),
    ("ARVEX, message me pick up the Parcel", "pick up the Parcel"),
    ("text me that I'm running late.", "I'm running late."),
    ("Can you text me to say the oven is off", "the oven is off"),
    ("send me a test message", TEST_TEXT),
    ("ARVEX, send me a test message please", TEST_TEXT),
    ("send that to my phone", ""),
])
def test_phrases(text, expected):
    assert MessageMeSkill().match(text) == expected


@pytest.mark.parametrize("text", [
    "message me when the build finishes", "text me if it rains", "what is a text message?",
    "message my wife that I'm late", "send a message to Bob", "message me", "text messages are old",
    "tell me a joke", "send that to Bob", "message me " + "x" * 700, ""])
def test_near_misses_go_elsewhere(text):
    assert MessageMeSkill().match(text) is None


async def test_sent_ok_only_to_the_configured_chat():
    skill, ctx, session, _ = build()
    assert await skill.run(ctx, "pick up the parcel") == SAID["sent"] == "Sent to your phone."
    url, kwargs = session.calls[0]
    assert url == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert kwargs["json"] == {"chat_id": "42", "text": "pick up the parcel"}
    assert len(session.calls) == 1


async def test_not_configured_makes_no_call():
    skill, ctx, session, _ = build(token="", chat="")
    assert await skill.run(ctx, "hi") == SAID["not_configured"]
    assert "Telegram" in SAID["not_configured"] and "ntfy" in SAID["not_configured"]
    assert session.calls == []


async def test_no_notifier_yet_says_not_set_up():
    skill = MessageMeSkill()
    ctx = SkillContext()
    skill.setup(ctx)
    assert await skill.run(ctx, "hi") == SAID["not_configured"]


@pytest.mark.parametrize("session", [FakeSession(status=500), FakeSession(status=401), Timeout()])
async def test_http_error_and_timeout_say_so_and_never_leak_the_token(session, caplog):
    skill, ctx, _, _ = build(session)
    tool = skill.tools()[0]
    with caplog.at_level(logging.DEBUG):
        said = await skill.run(ctx, "hello")
        result = await tool.run({"text": "hello"}, ToolContext())
    assert said == SAID["failed"] == "I couldn't reach your phone."
    assert result.text == said and not result.ok
    assert TOKEN not in caplog.text and TOKEN not in said and TOKEN not in result.text
    assert "SECRET" not in caplog.text
    assert caplog.records


async def test_dry_run_makes_no_call_and_logs_only_the_length(caplog):
    skill, ctx, session, _ = build(dry_run=True)
    with caplog.at_level(logging.INFO):
        said = await skill.run(ctx, "private words")
    assert session.calls == []
    assert said == SAID["dry_run"]
    assert "dry run: would send 13 characters via telegram" in caplog.text
    assert "private words" not in caplog.text


async def test_dry_run_covers_ntfy_too(caplog):
    session = FakeSession()
    channel = NtfyChannel("a-long-random-topic-name", "", session_factory=lambda: session, dry_run=True)
    with caplog.at_level(logging.INFO):
        assert await channel.send("abc", Urgency.URGENT)
    assert session.calls == [] and "dry run: would send 3 characters via ntfy" in caplog.text


async def test_text_is_cut_to_500_characters():
    skill, ctx, session, _ = build()
    await skill.run(ctx, "x" * 2000)
    assert len(session.calls[0][1]["json"]["text"]) == 500


async def test_rate_limit_still_applies():
    skill, ctx, session, _ = build()
    for _ in range(10):
        assert await skill.run(ctx, "ping") == SAID["sent"]
    assert await skill.run(ctx, "ping") == "I've sent a lot already, so I didn't send that one."
    assert len(session.calls) == 10


async def test_quiet_hours_hold_the_message():
    skill, ctx, session, notifier = build()
    notifier.quiet_hours = (time(22), time(7))
    notifier._wall_clock = lambda: datetime(2026, 1, 1, 23, 0)
    assert await skill.run(ctx, "later") == SAID["held"]
    assert session.calls == [] and list(notifier.held_to) == [("telegram", "later")]
    assert not notifier.held  # never joins the spoken digest queue


async def test_send_that_uses_the_last_reply():
    skill, ctx, session, _ = build()
    ctx.assistant = SimpleNamespace(brain=SimpleNamespace(history=[
        {"role": "user", "content": "recipe?"}, {"role": "assistant", "content": "Two eggs."},
        {"role": "user", "content": "thanks"}]))
    assert await skill.run(ctx, "") == SAID["sent"]
    assert session.calls[0][1]["json"]["text"] == "Two eggs."


async def test_send_that_with_nothing_said_sends_nothing():
    skill, ctx, session, _ = build()
    ctx.assistant = SimpleNamespace(brain=SimpleNamespace(history=[]))
    assert await skill.run(ctx, "") == SAID_NOTHING_TO_SEND
    assert session.calls == []


async def test_tool_sends_and_rejects_empty_text():
    skill, ctx, session, _ = build()
    tool = skill.tools()[0]
    assert isinstance(tool, MessageMeTool)
    result = await tool.run({"text": "milk"}, ToolContext())
    assert result.ok and result.text == SAID["sent"]
    for bad in ({}, {"text": "   "}, {"text": 5}):
        assert not (await tool.run(bad, ToolContext())).ok
    assert len(session.calls) == 1


async def test_telegram_is_only_sent_to_never_read():
    skill, ctx, session, _ = build()
    await skill.run(ctx, "hi")
    assert all(url.endswith("/sendMessage") for url, _ in session.calls)
    assert not any(hasattr(TelegramChannel, name) for name in ("poll", "receive", "get_updates"))


def test_dry_run_setting_reaches_every_http_channel(tmp_path, monkeypatch):
    from arvex.assistant import Assistant
    from arvex.config import Settings
    from arvex.notify import build_notifier

    from .fakes import FakeBrain, FakeSynth, RecordingHub

    hub = RecordingHub()
    assistant = Assistant(hub, FakeBrain("x"), FakeSynth())
    settings = Settings.from_env(tmp_path / "missing.env")
    assert not build_notifier(settings, hub, assistant).channels["telegram"].dry_run
    monkeypatch.setenv("ARVEX_ALERTS_DRY_RUN", "true")
    channels = build_notifier(settings, hub, assistant).channels
    assert channels["telegram"].dry_run and channels["ntfy"].dry_run


def build_ntfy(telegram=None, dry_run=False):
    session, clock = FakeSession(), Clock()
    channels = [NtfyChannel("a-long-random-topic-name", "", session_factory=lambda: session, dry_run=dry_run)]
    if telegram is not None:
        channels.append(telegram)
    notifier = Notifier(channels, clock=clock.mono, wall_clock=clock.wall)
    ctx = SkillContext(notifier=notifier)
    skill = MessageMeSkill()
    skill.setup(ctx)
    return skill, ctx, session, notifier


async def test_only_ntfy_set_up_posts_once_with_normal_priority():
    skill, ctx, session, _ = build_ntfy(telegram=TelegramChannel("", "", lambda: FakeSession()))
    assert await skill.run(ctx, TEST_TEXT) == SAID["sent"]
    assert len(session.calls) == 1
    url, kwargs = session.calls[0]
    assert url == "https://ntfy.sh/a-long-random-topic-name"
    assert kwargs["headers"]["Priority"] == "default"
    assert kwargs["data"] == TEST_TEXT.encode()


async def test_telegram_set_up_still_goes_to_telegram_only():
    telegram_session = FakeSession()
    telegram = TelegramChannel(TOKEN, "42", lambda: telegram_session)
    skill, ctx, ntfy_session, _ = build_ntfy(telegram=telegram)
    assert await skill.run(ctx, "hi") == SAID["sent"]
    assert len(telegram_session.calls) == 1 and ntfy_session.calls == []



async def test_telegram_failing_says_so_and_does_not_fall_back_to_ntfy():
    telegram = TelegramChannel(TOKEN, "42", lambda: FakeSession(status=500))
    skill, ctx, ntfy_session, _ = build_ntfy(telegram=telegram)
    assert await skill.run(ctx, "hi") == SAID["failed"]
    assert ntfy_session.calls == []

async def test_ntfy_messages_have_their_own_hourly_limit():
    skill, ctx, session, notifier = build_ntfy()
    for _ in range(10):
        assert await skill.run(ctx, "ping") == SAID["sent"]
    assert await skill.run(ctx, "ping") == SAID["limited"]
    assert len(session.calls) == 10
    for _ in range(3):  # ten messages left the 3-an-hour urgent budget alone
        assert await notifier._send_urgent("fire")
        notifier.cancel_urgent()
    assert not await notifier._send_urgent("one too many")


async def test_urgent_alerts_do_not_use_up_ntfy_messages():
    skill, ctx, session, notifier = build_ntfy()
    for _ in range(3):
        assert await notifier._send_urgent("fire")
        notifier.cancel_urgent()
    for _ in range(10):
        assert await skill.run(ctx, "ping") == SAID["sent"]


async def test_ntfy_quiet_hours_and_dry_run(caplog):
    skill, ctx, session, notifier = build_ntfy()
    notifier.quiet_hours = (time(22), time(7))
    notifier._wall_clock = lambda: datetime(2026, 1, 1, 23, 0)
    assert await skill.run(ctx, "later") == SAID["held"]
    assert session.calls == [] and list(notifier.held_to) == [("ntfy", "later")]

    skill, ctx, session, _ = build_ntfy(dry_run=True)
    with caplog.at_level(logging.INFO):
        assert await skill.run(ctx, "private words") == SAID["dry_run"]
    assert session.calls == [] and "private words" not in caplog.text


def test_find_skill_takes_the_phrase():
    skill, *_ = build()
    found = find_skill([skill], "message me: hello")
    assert found and found[1] == "hello"

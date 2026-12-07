"""Presence: keyboard/mouse idle time and the lock screen on top of what ARVEX heard (#67)."""

import asyncio
import logging
from types import SimpleNamespace

from arvex.notify import Notifier, build_notifier
from arvex.notify.presence import Presence
from arvex.skills import SkillContext
from arvex.skills.presence import PresenceSkill

from .test_notify import FakeChannel

WINDOW = 300.0


def boom():
    raise OSError("no windows here")


def test_locked_is_away_even_with_recent_input():
    p = Presence(lambda: 1.0, idle=lambda: 1.0, locked=lambda: True)
    assert p.seconds_since_present() is None
    assert not p.at_pc(WINDOW)


def test_recent_input_is_at_pc_without_being_heard():
    p = Presence(lambda: None, idle=lambda: 30.0, locked=lambda: False)
    assert p.at_pc(WINDOW)


def test_recent_heard_is_at_pc_while_idle():
    p = Presence(lambda: 10.0, idle=lambda: 9999.0, locked=lambda: False)
    assert p.at_pc(WINDOW)


def test_idle_and_not_heard_is_away():
    assert not Presence(lambda: 9999.0, idle=lambda: 9999.0, locked=lambda: False).at_pc(WINDOW)
    assert not Presence(lambda: None, idle=lambda: 9999.0, locked=lambda: False).at_pc(WINDOW)


def test_idle_reader_raises_falls_back_to_heard_and_logs_once(caplog):
    p = Presence(lambda: 10.0, idle=boom, locked=lambda: False)
    with caplog.at_level(logging.INFO):
        assert p.at_pc(WINDOW)
        assert p.at_pc(WINDOW)
    assert len([r for r in caplog.records if "idle time" in r.message]) == 1
    assert not Presence(lambda: 9999.0, idle=boom, locked=lambda: False).at_pc(WINDOW)


def test_lock_reader_raises_falls_back_to_heard():
    p = Presence(lambda: 10.0, idle=lambda: 9999.0, locked=boom)
    assert not p.locked()
    assert p.at_pc(WINDOW)


def test_no_windows_readers_is_heard_only():
    p = Presence(lambda: 10.0)
    p._idle = p._locked = None  # as on Linux, whatever platform runs the tests
    assert p.at_pc(WINDOW)
    p = Presence(lambda: None)
    p._idle = p._locked = None
    assert not p.at_pc(WINDOW)


async def test_notifier_routes_by_combined_presence():
    for locked, expected in ((False, "spoken"), (True, "telegram")):
        chans = {n: FakeChannel(n) for n in ("spoken", "telegram")}
        p = Presence(lambda: None, idle=lambda: 5.0, locked=lambda locked=locked: locked)
        n = Notifier(list(chans.values()), presence=p.seconds_since_present, presence_window=WINDOW)
        await n.notify("done")
        assert chans[expected].sent


def test_build_notifier_wires_presence():
    settings = SimpleNamespace(ui_url="http://127.0.0.1:1/", telegram_bot_token="", telegram_chat_id="",
                               ntfy_topic="", ntfy_url="", ntfy_token="", quiet_hours="", presence_minutes=5.0)
    assistant = SimpleNamespace(say=None, desktop_toasts_on=False, seconds_since_heard=lambda: 1.0)
    assert build_notifier(settings, None, assistant)._at_pc()


def notifier_with(**configured):
    chans = [FakeChannel(n, configured=configured.get(n, False)) for n in ("telegram", "ntfy")]
    return Notifier(chans)


def answer(presence, notifier=None):
    skill = PresenceSkill(presence)
    skill.setup(SkillContext(settings=SimpleNamespace(presence_minutes=5.0)))
    return asyncio.run(skill.run(SkillContext(notifier=notifier), "away"))


def test_skill_matches_only_the_question():
    s = PresenceSkill()
    for text in ("Am I away?", "ARVEX, where will alerts go?", "where will my alerts go right now"):
        assert s.match(text) == "away"
    for text in ("am I away from my goals in life", "what time is it", "send alerts to my phone"):
        assert s.match(text) is None


def test_skill_at_pc_answer():
    assert answer(Presence(lambda: None, idle=lambda: 5.0, locked=lambda: False)) == \
        "You're at the PC, so I'll tell you out loud."


def test_skill_locked_answer():
    locked = Presence(lambda: 1.0, idle=lambda: 5.0, locked=lambda: True)
    assert answer(locked, notifier_with(telegram=True)) == "The screen's locked, so alerts go to your phone."
    assert answer(locked, notifier_with(ntfy=True)) == "The screen's locked, so alerts go to your phone."


def test_skill_away_answer():
    away = Presence(lambda: None, idle=lambda: 9999.0, locked=lambda: False)
    assert answer(away, notifier_with(telegram=True)) == "You seem to be away, so alerts go to your phone."


def test_skill_no_phone_says_alerts_wait_on_screen():
    away = Presence(lambda: None, idle=lambda: 9999.0, locked=lambda: False)
    locked = Presence(lambda: 1.0, idle=lambda: 5.0, locked=lambda: True)
    for notifier in (None, notifier_with(), object()):
        assert answer(away, notifier) == "You seem to be away. No phone is set up, so alerts wait on the screen."
        assert answer(locked, notifier) == "The screen's locked. No phone is set up, so alerts wait on the screen."


def test_skill_at_pc_answer_ignores_phone():
    at_pc = Presence(lambda: None, idle=lambda: 5.0, locked=lambda: False)
    assert answer(at_pc, notifier_with(telegram=True)) == answer(at_pc)

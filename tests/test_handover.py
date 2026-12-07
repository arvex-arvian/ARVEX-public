"""Announce before taking the mouse and keyboard, then hand back (#1037). A fake desktop: no real input is sent."""

import asyncio
from pathlib import Path

import pytest

from arvex import handover as handover_module
from arvex.handover import (
    ANNOUNCE,
    BUSY,
    CARRY_ON,
    HAND_BACK,
    MAX_WAIT,
    STAY_AWAY_SECONDS,
    STOPPED,
    HandoverStopped,
    is_yes,
)

from .handover_fakes import he_moves_in, rig

WEB = Path(__file__).resolve().parents[1] / "web"


async def test_announce_wait_for_the_countdown_and_a_still_desk_then_hand_back():
    handover, clock, desk, said, _, shown = rig()
    desk.idle_seconds = lambda: 0.0 if clock.t < 105.5 else 2.0  # he keeps moving until 105.5
    async with handover.take("the printer dialog") as turn:
        assert clock.t >= 105.5  # never before the countdown ran out, nor while he moved
        clock.t += 1
        desk.idle_seconds = lambda: 0.0  # ARVEX's own click
        turn.sent()
        await turn.check()  # nothing since: carry on, no question
    assert said == [ANNOUNCE.format(reason="the printer dialog", seconds=5), HAND_BACK]
    assert shown == [{"type": "handover", "on": True, "reason": "the printer dialog", "seconds": 5},
                     {"type": "handover", "on": False}]
    assert desk.put_back == [("cursor", (300, 400)), ("window", 42)]


async def test_a_still_desk_still_waits_out_the_countdown():
    handover, clock, *_ = rig(last_input=0.0)  # nobody touched it for ages
    async with handover.take("x"):
        assert clock.t - 100.0 >= STAY_AWAY_SECONDS


async def test_hand_back_returns_him_to_where_he_was_when_it_started_not_at_the_announcement():
    handover, clock, desk, *_ = rig()

    def he_switches_windows_then_stops():
        if clock.t < 106:  # still at it just after the 5 s countdown
            desk.at, desk.window = (10, 20), 7
            return 0.0
        return 2.0

    desk.idle_seconds = he_switches_windows_then_stops
    async with handover.take("x"):
        pass
    assert desk.put_back == [("cursor", (10, 20)), ("window", 7)]


async def test_if_he_stays_busy_it_never_starts_and_leaves_his_screen_alone():
    handover, clock, desk, said, _, shown = rig()
    desk.idle_seconds = lambda: 0.0  # he never stops typing
    ran = []
    with pytest.raises(HandoverStopped):
        async with handover.take("x"):
            ran.append(True)
    assert ran == [] and clock.t - 100.0 >= MAX_WAIT
    assert said[-1] == BUSY and shown[-1] == {"type": "handover", "on": False}
    assert desk.put_back == []  # his cursor isn't pulled back while he works


@pytest.mark.parametrize("answer", ["yes, carry on", "Yes please.", "carry on", "OK", "yeah go ahead"])
async def test_he_moves_in_and_says_yes(answer):
    handover, clock, desk, said, asked, _ = rig(answers=[answer])
    async with handover.take("x") as turn:
        turn.sent()
        clock.t += 2
        desk.last_input = clock.t - 0.5
        await turn.check()
        await turn.check()  # answered once: not asked again for the same move
    assert asked == [CARRY_ON] and said[-1] == HAND_BACK


@pytest.mark.parametrize("answer", [
    "no", "stop", "", "don't carry on", "No, don’t carry on", "no carry on", "yeah no, stop",
    "no, don't continue", "carry on later", "wait", "maybe", "what?", "yeah nah", "yeah, leave it", "yeah hang on",
    "yes, I can't right now",
])
async def test_anything_but_a_plain_yes_stops_it_hands_back_and_tells_the_caller(answer):
    handover, clock, desk, said, _, shown = rig(answers=[answer])
    with pytest.raises(HandoverStopped):
        await he_moves_in(handover, clock, desk)
    assert said[-1] == STOPPED and shown[-1] == {"type": "handover", "on": False}
    assert desk.put_back == [("cursor", (300, 400)), ("window", 42)]


def test_is_yes_rejects_every_negation():
    assert not any(is_yes(a) for a in ["don't carry on", "dont continue", "yes but wait", "okay stop", "nope"])


async def test_no_answer_in_time_is_a_no(monkeypatch):
    monkeypatch.setattr(handover_module, "ANSWER_TIMEOUT", 0.01)

    async def never(line):
        await asyncio.Event().wait()

    handover, clock, desk, said, *_ = rig(ask=never)
    with pytest.raises(HandoverStopped):
        await he_moves_in(handover, clock, desk)
    assert said[-1] == STOPPED


async def test_a_failing_ask_is_a_no():
    async def broken(line):
        raise OSError("mic gone")

    handover, clock, desk, said, *_ = rig(ask=broken)
    with pytest.raises(HandoverStopped):
        await he_moves_in(handover, clock, desk)
    assert said[-1] == STOPPED


def test_handover_stopped_is_an_exception_steps_can_raise():
    assert issubclass(HandoverStopped, Exception)


def test_the_face_shows_the_card():
    assert '<script src="/static/handover-card.js"></script>' in (WEB / "index.html").read_text(encoding="utf-8")
    assert 'case "handover"' in (WEB / "app-messages.js").read_text(encoding="utf-8")
    js = (WEB / "handover-card.js").read_text(encoding="utf-8")
    assert "stay away" in js and "innerHTML" not in js

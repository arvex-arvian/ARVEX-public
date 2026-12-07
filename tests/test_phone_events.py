"""Phone-side events in ARVEX's log (#1099): the allow-lists, the log line, the rate limit and the socket branch.
Fake clock, aiohttp's test client, no network, phone or browser.
"""
# ruff: noqa: F811  (the socket tests take the imported `phone` fixture by name)

import asyncio
import contextlib
import logging
from datetime import datetime

import pytest

from arvex import phone_events
from arvex.phone_events import ALLOW, BURST, CAP, DROP, MUTE, MUTED_LINE, Limiter, PhoneEvent, line, parse

from .test_phone import devices, paired_socket, phone  # noqa: F401  (fixtures)

AT = int(datetime(2026, 11, 6, 12, 3, 4, 123000).timestamp() * 1000)  # the phone's clock, local time


def event(**extra):
    return {"type": "phone_event", "event": "audio_interrupted", "reason": "audio-session", "at": AT, **extra}


# --- what is read -------------------------------------------------------------------------------

def test_a_good_event_keeps_only_the_listed_fields():
    ev = parse(event(age_ms=8200, text="Call Mum at 6", token="tok", device="Dilshan's iPhone"))
    assert ev == PhoneEvent("audio_interrupted", "audio-session", AT, 8200)


@pytest.mark.parametrize("data", [
    {"event": "transcript", "at": AT},  # not on the list
    {"event": "audio_start"},  # no time
    {"event": "audio_start", "at": "1730790184123"},
    {"event": "audio_start", "at": True},
    {"event": "audio_start", "at": -5},
    {"event": "audio_start", "at": 1},  # 1970: Windows' fromtimestamp can raise this close to the epoch
    {"event": "audio_start", "at": 10**18},  # past datetime's range
    {"event": ["audio_start"], "at": AT},
])
def test_anything_else_is_not_an_event(data):
    assert parse(data) is None


@pytest.mark.parametrize("reason, kept", [
    ("decode-failed", "decode-failed"), ("NotAllowedError", "NotAllowedError"), ("track-ended", "track-ended"),
    ("x" * 40, "x" * 40), ("x" * 41, "other"), ("r" * 500, "other"), ("x\nERROR fake", "other"),
    ("a: b", "other"), ("café", "other"), ("   ", "other"), (5, "other"), (None, ""), ("", ""),
])
def test_a_reason_is_listed_or_short_plain_words(reason, kept):
    assert parse(event(reason=reason)).reason == kept


def test_numbers_out_of_range_are_dropped_or_clamped():
    ev = parse(event(event="ws_reconnect", code=99999, offline_s=-1, age_ms=10**9))
    assert (ev.code, ev.offline_s, ev.age_ms) == (None, None, phone_events.MAX_AGE_MS)
    ev = parse(event(event="ws_reconnect", code=1006, offline_s=12.44, age_ms=-3))
    assert (ev.code, ev.offline_s, ev.age_ms) == (1006, 12.44, 0)
    assert parse(event(code=True)).code is None


# --- the log line -------------------------------------------------------------------------------

def test_the_line_has_the_phone_time_and_the_wait_and_no_colon():
    assert line(parse(event(age_ms=8200))) == \
        "[phone] audio interrupted audio-session (phone 12.03.04.123, queued 8.2 s)"
    assert line(parse(event(event="audio_start", reason=None))) == "[phone] audio start (phone 12.03.04.123)"
    text = line(parse(event(event="ws_reconnect", reason=None, code=1006, offline_s=12.44)))
    assert text == "[phone] socket reconnect code 1006 offline 12.4 s (phone 12.03.04.123)"
    assert ":" not in text


def test_cut_offs_mic_trouble_and_drops_are_warnings_the_rest_info():
    warn = {name for name, (_, lvl) in phone_events.EVENTS.items() if lvl == logging.WARNING}
    assert warn == {"audio_interrupted", "ws_reconnect", "mic_denied", "mic_error", "wake_lock_failed"}


def test_a_turn_s_latency_is_two_numbers_in_range_and_nothing_else():
    # #1970: the end of speech to the first word on the phone, and the PC's answer time. No text ever.
    ev = parse(event(event="voice_latency", reason=None, total_ms=2350, reply_ms=1600, text="what's the time"))
    assert ev == PhoneEvent("voice_latency", "", AT, 0, total_ms=2350, reply_ms=1600)
    assert line(ev) == "[phone] voice latency total 2350 ms reply 1600 ms (phone 12.03.04.123)"
    odd = parse(event(event="voice_latency", total_ms=-1, reply_ms=10**7))
    assert (odd.total_ms, odd.reply_ms) == (None, None)
    assert parse(event(event="voice_latency", total_ms=2.5)).total_ms is None
    assert parse(event(event="voice_latency", total_ms=True)).total_ms is None


# --- the limit ----------------------------------------------------------------------------------

def test_a_burst_of_60_lets_50_through_then_it_refills_at_20_a_second():
    limiter = Limiter()
    assert [limiter.allow("a", 0.0) for _ in range(60)].count(ALLOW) == BURST
    assert limiter.allow("b", 0.0) == ALLOW  # another phone has its own bucket
    assert [limiter.allow("a", 1.0) for _ in range(30)].count(ALLOW) == 20


def test_a_clock_that_goes_backwards_neither_refills_nor_drains_the_bucket():
    limiter = Limiter()
    assert [limiter.allow("a", 10.0) for _ in range(BURST)].count(ALLOW) == BURST
    assert limiter.allow("a", 5.0) == DROP  # the clock stepped back: no free tokens
    assert [limiter.allow("a", 6.0) for _ in range(30)].count(ALLOW) == 20  # and no debt either: 1 s refills 20


def test_past_the_soft_cap_a_phone_is_muted_once_until_the_window_ends():
    limiter = Limiter()
    verdicts = [limiter.allow("a", i * 0.1) for i in range(CAP + 50)]  # 10 a second: the bucket never runs out
    assert verdicts.count(ALLOW) == CAP and verdicts.count(MUTE) == 1 and verdicts[CAP] == MUTE
    assert set(verdicts[CAP + 1:]) == {DROP}
    assert limiter.allow("a", phone_events.CAP_WINDOW + 1) == ALLOW
    limiter.clear()
    assert limiter.buckets == {}


def test_record_logs_the_muted_line_once(caplog):
    limiter = Limiter(cap=2)
    with caplog.at_level(logging.INFO, logger="arvex.phone"):
        written = [phone_events.record(event(), "a", 0.0, limiter) for _ in range(5)]
    assert written == [True, True, True, False, False]
    assert [r.getMessage() for r in caplog.records][-1] == MUTED_LINE
    assert phone_events.record({"event": "nope"}, "a", 0.0, Limiter()) is False


# --- the phone's socket -------------------------------------------------------------------------

async def settle(phone, ws):
    """A stop_all after the events: once the hub has it, the PC has read everything sent before it."""
    await ws.send_json({"type": "stop_all"})
    for _ in range(200):
        if phone.received:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the PC never read the socket")


def phone_lines(caplog):
    return [r for r in caplog.records if r.name == "arvex.phone" and r.getMessage().startswith("[phone]")]


async def test_a_paired_phone_s_events_are_logged_and_never_reach_the_hub(phone, caplog):
    ws, _, _ = await paired_socket(phone)
    with caplog.at_level(logging.INFO, logger="arvex.phone"):
        await ws.send_json(event(age_ms=8200))
        await ws.send_json({"type": "phone_event", "event": "audio_start", "at": AT})
        await ws.send_json({"type": "phone_event", "event": "bogus", "at": AT})
        await settle(phone, ws)
    records = phone_lines(caplog)
    assert [(r.levelno, r.getMessage()) for r in records] == [
        (logging.WARNING, "[phone] audio interrupted audio-session (phone 12.03.04.123, queued 8.2 s)"),
        (logging.INFO, "[phone] audio start (phone 12.03.04.123)"),
    ]
    assert phone.received == [{"type": "stop_all"}]  # no phone_event got to the hub
    await ws.close()


async def test_a_burst_of_60_events_logs_50(phone, caplog):
    ws, _, _ = await paired_socket(phone)  # the devices' clock stands still, so nothing refills
    with caplog.at_level(logging.INFO, logger="arvex.phone"):
        for _ in range(60):
            await ws.send_json({"type": "phone_event", "event": "page_hidden", "at": AT})
        await settle(phone, ws)
    assert len(phone_lines(caplog)) == BURST
    await ws.close()


async def test_nothing_private_in_a_payload_reaches_the_log(phone, caplog):
    ws, token, _ = await paired_socket(phone)
    with caplog.at_level(logging.DEBUG):
        await ws.send_json(event(text="Tell Sam I love her", token=token, device="Dilshan's iPhone",
                                 reason="r" * 500, detail="Q" * 500))
        await ws.send_json(event(reason="x\nERROR fake"))
        await ws.send_json(event(event="mic_error", reason="Microphone (iPhone) failed: label"))
        await settle(phone, ws)
    logged = caplog.text + "\n".join(r.getMessage() for r in caplog.records)
    for private in ("Tell Sam", token, "Dilshan", "rrrr", "QQQQ", "ERROR fake", "Microphone"):
        assert private not in logged
    assert [r.getMessage() for r in phone_lines(caplog)] == [
        "[phone] audio interrupted other (phone 12.03.04.123)"] * 2 + ["[phone] mic error other (phone 12.03.04.123)"]
    await ws.close()


async def test_an_unpaired_socket_logs_no_event(phone, caplog):
    ws = await phone.ws_connect("/api/ws")
    with caplog.at_level(logging.INFO, logger="arvex.phone"):
        await ws.send_json({"type": "hello", "token": "guess"})
        await ws.send_json(event())
        await ws.receive(timeout=2)
    assert ws.close_code == 4401 and phone_lines(caplog) == []


async def test_after_forget_my_phones_the_old_socket_logs_nothing(phone, caplog):
    ws, _, _ = await paired_socket(phone)
    phone.devices.forget_all()
    with caplog.at_level(logging.INFO, logger="arvex.phone"):
        with contextlib.suppress(ConnectionError, RuntimeError):
            await ws.send_json(event())
        await ws.receive(timeout=2)
    assert phone_lines(caplog) == []

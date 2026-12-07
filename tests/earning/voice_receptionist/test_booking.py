"""Slot checks, business hours, settings and the Google Calendar provider. No FastAPI needed."""

from __future__ import annotations

import json
from datetime import datetime, time, timedelta, timezone

import pytest

httpx = pytest.importorskip("httpx", reason="httpx is not installed: pip install -r requirements-dev.txt")

from app.booking import GoogleCalendar, Interval, StaticCalendar, check_slot, localize  # noqa: E402
from app.config import Settings, _parse_hours  # noqa: E402

# A fixed "now": Monday 3 Nov 2025, 08:00 Melbourne time.
MEL = Settings().tz
NOW = datetime(2025, 11, 3, 8, 0, tzinfo=MEL)


def at(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2025, 11, day, hour, minute, tzinfo=MEL)


def test_free_slot_in_hours_is_available():
    r = check_slot(at(4, 10), 30, Settings(), StaticCalendar(), now=NOW)
    assert r.available and r.reason == "ok" and r.alternatives == []


def test_weekend_is_closed_and_suggests_monday():
    # Sat 8 Nov is closed by default; next open slots are Mon 10 Nov from 09:00
    r = check_slot(at(8, 10), 30, Settings(), StaticCalendar(), now=NOW)
    assert not r.available
    assert r.reason == "outside_business_hours"
    assert r.alternatives[0] == at(10, 9)
    assert r.alternatives[1] == at(10, 9, 30)


def test_after_closing_time_is_rejected():
    r = check_slot(at(4, 16, 45), 30, Settings(), StaticCalendar(), now=NOW)  # ends 17:15
    assert not r.available and r.reason == "outside_business_hours"


def test_busy_slot_offers_next_free_times():
    cal = StaticCalendar([Interval(at(4, 10), at(4, 11))])
    r = check_slot(at(4, 10, 30), 30, Settings(), cal, now=NOW)
    assert not r.available and r.reason == "busy"
    assert r.alternatives == [at(4, 11), at(4, 11, 30), at(4, 12)]


def test_partial_overlap_counts_as_busy():
    cal = StaticCalendar([Interval(at(4, 10, 15), at(4, 10, 45))])
    assert not check_slot(at(4, 10), 30, Settings(), cal, now=NOW).available
    # back-to-back is fine
    assert check_slot(at(4, 10, 45), 15, Settings(), cal, now=NOW).available


def test_notice_period_blocks_short_notice():
    r = check_slot(at(3, 8, 30), 30, Settings(), StaticCalendar(), now=NOW)
    assert r.reason == "too_soon"
    assert all(a >= NOW + timedelta(minutes=60) for a in r.alternatives)
    assert r.alternatives[0] == at(3, 9)


def test_too_far_ahead():
    r = check_slot(NOW + timedelta(days=90), 30, Settings(), StaticCalendar(), now=NOW)
    assert not r.available and r.reason == "too_far_ahead"


def test_naive_time_is_business_local_and_utc_is_converted():
    s = Settings()
    assert localize(datetime(2025, 11, 4, 10, 0), s) == at(4, 10)
    # 23:00 UTC on 3 Nov is 10:00 on 4 Nov in Melbourne (UTC+11 in November)
    utc = datetime(2025, 11, 3, 23, 0, tzinfo=timezone.utc)
    assert check_slot(utc, 30, s, StaticCalendar(), now=NOW).available


def test_business_hours_parsing():
    hours = _parse_hours(json.dumps({"Monday": ["08:30", "12:00"], "sat": ["10:00", "14:00"]}))
    assert hours == {0: (time(8, 30), time(12, 0)), 5: (time(10, 0), time(14, 0))}
    with pytest.raises(ValueError):
        _parse_hours(json.dumps({"funday": ["09:00", "10:00"]}))
    with pytest.raises(ValueError):
        _parse_hours(json.dumps({"mon": ["17:00", "09:00"]}))


def test_settings_from_env():
    s = Settings.from_env({"WEBHOOK_SECRET": "x", "SLOT_MINUTES": "15", "BUSINESS_TZ": "America/New_York"})
    assert s.webhook_secret == "x" and s.slot_minutes == 15 and str(s.tz) == "America/New_York"


def test_google_calendar_freebusy_and_insert_offline():
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers["Authorization"] == "Bearer tok"
        if request.url.path.endswith("/freeBusy"):
            body = json.loads(request.content)
            assert body["items"] == [{"id": "cal@example.test"}]
            return httpx.Response(
                200,
                json={
                    "calendars": {
                        "cal@example.test": {"busy": [{"start": "2025-11-03T23:00:00Z", "end": "2025-11-04T00:00:00Z"}]}
                    }
                },
            )
        if request.url.path.endswith("/events"):
            return httpx.Response(200, json={"id": "evt123"})
        return httpx.Response(404)

    client = httpx.Client(transport=httpx.MockTransport(handler))
    cal = GoogleCalendar("cal@example.test", "tok", client=client)

    busy = cal.busy(at(4, 9), at(4, 17))
    assert busy == [Interval(at(4, 10), at(4, 11))]
    r = check_slot(at(4, 10, 30), 30, Settings(), cal, now=NOW)
    assert not r.available and r.alternatives[0] == at(4, 11)

    assert cal.create_event(at(4, 11), at(4, 11, 30), "Consult: Sam", "notes") == "evt123"
    assert any(req.url.path.endswith("/events") for req in seen)


def test_google_calendar_needs_config():
    with pytest.raises(ValueError):
        GoogleCalendar("", "")


def test_service_account_token_refreshes_only_when_needed():
    from app.booking import ServiceAccountToken

    class FakeCreds:
        def __init__(self):
            self.valid, self.token, self.refreshes = False, None, 0

        def refresh(self, request):
            self.refreshes += 1
            self.valid, self.token = True, f"tok{self.refreshes}"

    creds = FakeCreds()
    provider = ServiceAccountToken("unused.json", credentials=creds, request_factory=object)
    assert provider() == "tok1" and provider() == "tok1" and creds.refreshes == 1
    creds.valid = False  # expired
    assert provider() == "tok2"

    seen = []
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda req: seen.append(req.headers["Authorization"]) or httpx.Response(200, json={"id": "e1"})
        )
    )
    GoogleCalendar("cal", provider, client=client).create_event(at(4, 9), at(4, 10), "s", "d")
    assert seen == ["Bearer tok2"]


def test_build_calendar_choices():
    from app.booking import build_calendar

    assert isinstance(build_calendar(Settings(calendar_provider="static")), StaticCalendar)
    g = build_calendar(Settings(calendar_provider="google", google_calendar_id="c", google_access_token="t"))
    assert isinstance(g, GoogleCalendar)
    with pytest.raises(ValueError):
        build_calendar(Settings(calendar_provider="calcom"))

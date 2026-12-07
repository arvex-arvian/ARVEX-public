"""Endpoint tests: /tools/check-availability and /tools/book."""

from __future__ import annotations

from datetime import timedelta

from app.booking import Interval, StaticCalendar

from .conftest import H, next_weekday, rows


def test_check_availability_free_and_busy(client, settings, cal):
    start = next_weekday(settings, 1, 10)  # a Tuesday 10:00, at least 2 days out
    r = client.post("/tools/check-availability", json={"start": start.isoformat(), "duration_minutes": 30}, headers=H)
    assert r.status_code == 200 and r.json()["available"] is True
    assert r.json()["say"].startswith("Yes,")

    cal._busy.append(Interval(start, start + timedelta(hours=1)))
    r = client.post("/tools/check-availability", json={"start": start.isoformat()}, headers=H).json()
    assert r["available"] is False and r["reason"] == "busy"
    assert len(r["alternatives"]) == 3
    assert "nearest free times" in r["say"]


def test_naive_start_is_accepted(client, settings):
    start = next_weekday(settings, 2, 11).replace(tzinfo=None)  # no time zone: business local
    r = client.post("/tools/check-availability", json={"start": start.isoformat()}, headers=H)
    assert r.json()["available"] is True


def test_book_creates_event_logs_and_emails(client, settings, cal, fake_smtp):
    start = next_weekday(settings, 3, 14)
    body = {
        "start": start.isoformat(),
        "duration_minutes": 30,
        "caller_name": "Sam Lee",
        "caller_phone": "+1 555 0101",
        "service": "Consultation",
        "call_id": "c-1",
    }
    r = client.post("/tools/book", json=body, headers=H).json()
    assert r["booked"] is True and r["event_id"]
    assert cal.events[0]["summary"] == "Consultation: Sam Lee"

    row = rows(settings)[0]
    assert row["kind"] == "booking" and row["caller_name"] == "Sam Lee" and row["call_id"] == "c-1"
    assert fake_smtp.sent and fake_smtp.sent[0]["Subject"].startswith("New booking: Sam Lee")
    assert fake_smtp.sent[0]["To"] == "owner@example.test"

    # same slot again is now taken
    r2 = client.post("/tools/book", json=body, headers=H).json()
    assert r2["booked"] is False and r2["reason"] == "busy" and r2["alternatives"]


def test_book_calendar_failure_becomes_urgent_callback(settings, make_client, fake_smtp):
    class Broken(StaticCalendar):
        def create_event(self, *a, **k):
            raise RuntimeError("calendar down")

    c = make_client(Broken())
    start = next_weekday(settings, 0, 9)
    body = {"start": start.isoformat(), "caller_name": "Ana", "caller_phone": "555-0102"}
    r = c.post("/tools/book", json=body, headers=H).json()
    assert r["booked"] is False and r["reason"] == "calendar_error"
    assert "call you back" in r["say"]
    row = rows(settings)[0]
    assert row["kind"] == "booking_failed" and row["urgency"] == "urgent"
    assert fake_smtp.sent[0]["Subject"].startswith("[URGENT]")


class BusyDown(StaticCalendar):
    """Free/busy read fails, as when a Google access token has expired."""

    def busy(self, *a, **k):
        raise RuntimeError("freeBusy 401")


def test_book_calendar_read_failure_keeps_the_caller(settings, make_client, fake_smtp):
    c = make_client(BusyDown())
    body = {"start": next_weekday(settings, 0, 9).isoformat(), "caller_name": "Ana", "caller_phone": "555-0102"}
    r = c.post("/tools/book", json=body, headers=H)
    assert r.status_code == 200
    assert r.json()["booked"] is False and r.json()["reason"] == "calendar_error"
    assert "call you back" in r.json()["say"]
    row = rows(settings)[0]
    assert row["kind"] == "booking_failed" and row["urgency"] == "urgent" and row["caller_phone"] == "555-0102"
    assert fake_smtp.sent[0]["Subject"].startswith("[URGENT]")


def test_check_availability_calendar_read_failure_offers_message(settings, make_client):
    c = make_client(BusyDown())
    r = c.post("/tools/check-availability", json={"start": next_weekday(settings, 1, 10).isoformat()}, headers=H)
    assert r.status_code == 200
    assert r.json()["available"] is False and r.json()["reason"] == "calendar_error"
    assert "take a message" in r.json()["say"]


def test_newline_in_caller_name_still_books_and_emails(client, settings, fake_smtp):
    start = next_weekday(settings, 3, 15).isoformat()
    body = {"start": start, "caller_name": "Jane\r\nDoe", "caller_phone": "555-0105"}
    r = client.post("/tools/book", json=body, headers=H)
    assert r.status_code == 200 and r.json()["booked"] is True
    assert fake_smtp.sent[0]["Subject"].startswith("New booking: Jane Doe")

"""Shared fixtures for the voice receptionist webhook kit (#1072).

Everything runs offline: no real calendar, SMTP server or Google Sheet, and every caller is a
fictional 555 number. The kit is a standalone service, so its `app` package is put on the path
here; nothing in ARVEX imports it.

The endpoint tests need the kit's FastAPI (webhook-kit/requirements-dev.txt), which ARVEX itself
does not use. Without it each of those tests skips with the reason below; the slot, calendar,
config and guard tests still run. Without httpx the whole folder skips.
"""

from __future__ import annotations

import csv
import smtplib
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

KIT = (Path(__file__).resolve().parents[3] / "dilshans-requests" / "earning"
       / "2026-11-24-voice-receptionist-gig" / "webhook-kit")
if str(KIT) not in sys.path:
    sys.path.insert(0, str(KIT))

# The kit's calendar and message code import httpx (in requirements-dev.txt). In a venv without it the
# whole folder skips with this reason instead of failing collection (#2068).
pytest.importorskip("httpx", reason="httpx is not installed: pip install -r requirements-dev.txt")

from app.booking import StaticCalendar  # noqa: E402
from app.config import Settings  # noqa: E402

H = {"X-Webhook-Secret": "test-secret"}
NO_FASTAPI = "the kit's FastAPI is not installed: pip install -r webhook-kit/requirements-dev.txt"


class FakeSMTP:
    """Stands in for smtplib.SMTP and records what would have been sent."""

    sent: list = []
    fail = False

    def __init__(self, host, port, timeout=None):
        self.host, self.port = host, port
        self.started_tls = False
        self.logged_in = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.started_tls = True

    def login(self, user, password):
        self.logged_in = user

    def send_message(self, msg):
        if FakeSMTP.fail:
            raise smtplib.SMTPServerDisconnected("boom")
        FakeSMTP.sent.append(msg)


@pytest.fixture
def fake_smtp(monkeypatch):
    FakeSMTP.sent = []
    FakeSMTP.fail = False
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    return FakeSMTP


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        webhook_secret="test-secret",
        business_tz="Australia/Melbourne",
        message_log_path=str(tmp_path / "messages.csv"),
        smtp_host="smtp.example.test",
        smtp_port=587,
        smtp_user="bot@example.test",
        smtp_password="not-a-real-password",
        smtp_from="bot@example.test",
        owner_email="owner@example.test",
        business_name="Test Clinic",
    )


@pytest.fixture
def cal():
    return StaticCalendar()


@pytest.fixture
def make_client(settings, fake_smtp):
    """Builds a TestClient for the kit's app, or skips the test when FastAPI is not installed."""
    testclient = pytest.importorskip("fastapi.testclient", reason=NO_FASTAPI)
    from app.main import create_app

    def make(calendar=None, sheet_client=None):
        app = create_app(settings, calendar=calendar or StaticCalendar(), sheet_client=sheet_client)
        return testclient.TestClient(app)

    return make


@pytest.fixture
def client(make_client, cal):
    return make_client(cal)


def rows(settings):
    with open(settings.message_log_path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def next_weekday(settings: Settings, weekday: int, hour: int, minute: int = 0, min_days: int = 2) -> datetime:
    """A business-local datetime on the next `weekday` (0=Mon) at least `min_days` from now."""
    now = datetime.now(settings.tz)
    day = (now + timedelta(days=min_days)).date()
    while day.weekday() != weekday:
        day += timedelta(days=1)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=settings.tz)

"""Endpoint tests: /tools/take-message and /calls/summary, with the CSV, Sheet and email paths."""

from __future__ import annotations

import json

import pytest

httpx = pytest.importorskip("httpx", reason="httpx is not installed: pip install -r requirements-dev.txt")

from app import messages, notify  # noqa: E402
from app.messages import safe_cell  # noqa: E402

from .conftest import H, rows  # noqa: E402


@pytest.mark.parametrize("category", ["emergency", "payment", "complaint"])
def test_human_only_categories_are_always_urgent(client, settings, fake_smtp, category):
    body = {
        "caller_name": "Jo",
        "caller_phone": "555-0103",
        "message": "Please call me",
        "category": category,
        "urgency": "normal",
    }
    r = client.post("/tools/take-message", json=body, headers=H).json()
    assert r["ok"] and r["logged"] and r["emailed"]
    assert rows(settings)[0]["urgency"] == "urgent"
    assert fake_smtp.sent[0]["Subject"].startswith("[URGENT] Test Clinic")


def test_general_message_not_urgent(client, settings, fake_smtp):
    client.post("/tools/take-message", json={"caller_phone": "555-0133", "message": "Do you open Sundays?"}, headers=H)
    assert rows(settings)[0]["urgency"] == "normal"
    assert not fake_smtp.sent[0]["Subject"].startswith("[URGENT]")


def test_spreadsheet_formula_injection_is_neutralised(client, settings):
    body = {"caller_name": '=HYPERLINK("http://evil")', "caller_phone": "+1 555 0104", "message": "@SUM(1)\nline2"}
    client.post("/tools/take-message", json=body, headers=H)
    row = rows(settings)[0]
    assert row["caller_name"].startswith("'=")
    assert row["text"] == "'@SUM(1) line2"
    assert safe_cell("+15550104") == "'+15550104"  # phone numbers are kept, just made literal


def test_sheet_logging_posts_row(settings, make_client):
    posted = []

    def handler(request):
        posted.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    settings.sheet_webhook_url = "https://script.example.test/exec"
    c = make_client(sheet_client=httpx.Client(transport=httpx.MockTransport(handler)))
    r = c.post("/tools/take-message", json={"caller_phone": "555-0144", "message": "hello"}, headers=H).json()
    assert r["sheet"] is True and posted[0]["text"] == "hello"


def test_sheet_outage_does_not_lose_message(settings, make_client):
    settings.sheet_webhook_url = "https://script.example.test/exec"
    down = httpx.Client(transport=httpx.MockTransport(lambda req: httpx.Response(500)))
    c = make_client(sheet_client=down)
    r = c.post("/tools/take-message", json={"caller_phone": "555-0155", "message": "hello"}, headers=H).json()
    assert r["ok"] and r["logged"] and r["sheet"] is False
    assert rows(settings)[0]["text"] == "hello"


def test_own_sheet_client_is_closed(monkeypatch):
    made = []

    class Recording(httpx.Client):
        def __init__(self, **kw):
            super().__init__(transport=httpx.MockTransport(lambda req: httpx.Response(200)), **kw)
            made.append(self)

    monkeypatch.setattr(messages.httpx, "Client", Recording)
    assert messages.post_to_sheet("https://script.example.test/exec", {"text": "hi"}) is True
    assert len(made) == 1 and made[0].is_closed


def test_newline_in_subject_is_flattened_not_raised(settings, fake_smtp):
    assert notify.build_email(settings, "From Jane\r\nBcc: x@example.test", "body")["Subject"] == (
        "From Jane Bcc: x@example.test"
    )
    assert notify.send_summary(settings, "Jane\nDoe", "body") is True
    assert fake_smtp.sent[0]["Subject"] == "Jane Doe"


def test_smtp_not_configured_still_logs(settings, make_client, fake_smtp):
    settings.smtp_host = ""
    c = make_client()
    r = c.post("/tools/take-message", json={"caller_phone": "555-0166", "message": "hi"}, headers=H).json()
    assert r["ok"] and r["logged"] and r["emailed"] is False
    assert fake_smtp.sent == []


def test_smtp_failure_is_reported_not_raised(client, fake_smtp):
    fake_smtp.fail = True
    r = client.post("/tools/take-message", json={"caller_phone": "555-0177", "message": "hi"}, headers=H).json()
    assert r["ok"] and r["emailed"] is False


def test_sms_email_gateway_is_added_as_recipient(settings, make_client, fake_smtp):
    settings.owner_sms_email = "5550100@sms.example.test"
    c = make_client()
    c.post("/tools/take-message", json={"caller_phone": "555-0188", "message": "hi"}, headers=H)
    assert fake_smtp.sent[0]["To"] == "owner@example.test, 5550100@sms.example.test"


def test_call_summary(client, settings, fake_smtp):
    body = {"call_id": "c-9", "caller_phone": "555-0199", "summary": "Asked about prices.", "outcome": "answered_faq"}
    r = client.post("/calls/summary", json=body, headers=H).json()
    assert r["ok"] and r["emailed"]
    row = rows(settings)[0]
    assert row["kind"] == "summary" and row["category"] == "answered_faq"
    assert "call summary (answered_faq)" in fake_smtp.sent[0]["Subject"]


def test_validation_errors(client):
    assert (
        client.post("/tools/take-message", json={"caller_phone": "555-0100", "message": ""}, headers=H).status_code
        == 422
    )
    assert (
        client.post(
            "/tools/take-message", json={"caller_phone": "555-0100", "message": "x", "category": "sales"}, headers=H
        ).status_code
        == 422
    )
    assert client.post("/tools/check-availability", json={"start": "not a date"}, headers=H).status_code == 422

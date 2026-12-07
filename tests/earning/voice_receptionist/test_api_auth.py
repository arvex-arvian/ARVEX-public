"""Endpoint tests: who may call the tools, and how a malformed body is answered."""

from __future__ import annotations

from pathlib import Path

import pytest

from .conftest import H

ENDPOINTS = ["/tools/check-availability", "/tools/book", "/tools/take-message", "/calls/summary"]
JSON = {"Content-Type": "application/json"}


def test_health_needs_no_auth(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_wrong_or_missing_secret_is_rejected(client):
    body = {"caller_phone": "+1 555 0100", "message": "hi"}
    assert client.post("/tools/take-message", json=body).status_code == 401
    assert client.post("/tools/take-message", json=body, headers={"X-Webhook-Secret": "nope"}).status_code == 401


def test_fails_closed_without_configured_secret(settings, make_client):
    settings.webhook_secret = ""
    c = make_client()
    body = {"caller_phone": "555-0100", "message": "hi"}
    r = c.post("/tools/take-message", json=body, headers={"X-Webhook-Secret": ""})
    assert r.status_code == 503


@pytest.mark.parametrize("path", ENDPOINTS)
def test_every_tool_endpoint_needs_the_secret(client, settings, path):
    r = client.post(path, json={}, headers={"X-Webhook-Secret": "test-secre"})
    assert r.status_code == 401
    assert not Path(settings.message_log_path).exists()  # nothing logged for an unsigned call


def test_body_that_is_not_json_gets_400(client):
    r = client.post("/tools/take-message", content=b'{"caller_phone": "555-0100",', headers={**H, **JSON})
    assert r.status_code == 400
    assert r.json() == {"detail": "Request body is not valid JSON"}


def test_unsigned_body_that_is_not_json_still_gets_401(client):
    assert client.post("/tools/book", content=b"not json", headers=JSON).status_code == 401
    wrong = {"X-Webhook-Secret": "nope", **JSON}
    assert client.post("/tools/book", content=b"not json", headers=wrong).status_code == 401

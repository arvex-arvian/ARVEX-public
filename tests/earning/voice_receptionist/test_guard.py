"""The shared-secret check, the bad-JSON rule and placeholder settings. No FastAPI needed."""

from __future__ import annotations

from pathlib import Path

from app.config import Settings
from app.guard import is_bad_json, secret_problem

from .conftest import KIT


def test_matching_secret_passes():
    assert secret_problem("test-secret", "test-secret") is None


def test_wrong_missing_or_partial_secret_is_401():
    for given in ("", "nope", "test-secre", "test-secret ", "TEST-SECRET"):
        assert secret_problem(given, "test-secret") == (401, "Invalid webhook secret"), given


def test_no_configured_secret_refuses_everyone():
    assert secret_problem("", "") == (503, "WEBHOOK_SECRET is not configured")
    assert secret_problem("anything", "")[0] == 503


def test_only_a_json_decode_error_counts_as_bad_json():
    assert is_bad_json([{"type": "json_invalid", "loc": ("body", 28)}])
    assert not is_bad_json([{"type": "missing", "loc": ("body", "message")}])
    assert not is_bad_json([])


def test_placeholders_from_env_example_count_as_unset():
    env = {"WEBHOOK_SECRET": "YOUR_WEBHOOK_SECRET", "SMTP_HOST": "YOUR_SMTP_HOST",
           "OWNER_EMAIL": "YOUR_OWNER_EMAIL", "BUSINESS_NAME": "YOUR_BUSINESS_NAME"}
    s = Settings.from_env(env)
    assert s.webhook_secret == "" and s.smtp_host == "" and s.owner_email == ""
    assert s.business_name == "Your business"
    assert secret_problem("YOUR_WEBHOOK_SECRET", s.webhook_secret)[0] == 503


def test_env_example_loads_and_fails_closed():
    lines = (KIT / ".env.example").read_text(encoding="utf-8").splitlines()
    env = dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))
    assert "WEBHOOK_SECRET" in env and all(value == f"YOUR_{key}" for key, value in env.items()), env
    s = Settings.from_env(env)
    assert s.webhook_secret == "" and s.smtp_password == "" and s.calendar_provider == "static"
    assert str(s.tz) == "Australia/Melbourne"


def test_unset_or_placeholder_tz_warns(caplog):
    for env in ({}, {"BUSINESS_TZ": "YOUR_BUSINESS_TZ"}):
        caplog.clear()
        assert str(Settings.from_env(env).tz) == "Australia/Melbourne"
        assert "BUSINESS_TZ is not set" in caplog.text
    caplog.clear()
    Settings.from_env({"BUSINESS_TZ": "America/New_York"})
    assert "BUSINESS_TZ" not in caplog.text


def test_kit_python_files_stay_under_200_lines():
    for path in sorted((KIT / "app").glob("*.py")) + sorted(Path(__file__).parent.glob("*.py")):
        assert len(path.read_text(encoding="utf-8").splitlines()) < 200, path.name

"""The phone-related roles describe the free-only plan (#45, docs/design/phase-2.md "iPhone limits" and "What it
costs"): Telegram, ntfy, Web Push, Tailscale, the home-screen web app and Apple Shortcuts, never paid services."""

import pathlib
import re

AGENTS = pathlib.Path(__file__).resolve().parents[1] / ".claude" / "agents"
ROLES = ("integrations-engineer", "ios-developer", "mobile-qa-tester", "reliability-engineer")


def text(role):
    return (AGENTS / f"{role}.md").read_text(encoding="utf-8")


def test_no_role_plans_a_paid_phone_service():
    for role in ROLES:
        body = text(role)
        assert "twilio" not in body.lower(), role
        assert not re.search(r"send_sms|price per SMS|xcodebuild|XCTest|SwiftUI", body), role
        assert not re.search(r"try in TestFlight|TestFlight checklist", body), role


def test_each_role_names_the_free_pieces():
    assert all(w in text("integrations-engineer") for w in ("Telegram", "ntfy", "Web Push", "stop and ask"))
    assert all(w in text("ios-developer") for w in ("web/phone/", "shortcuts/", "Tailscale", "passkey"))
    assert all(w in text("mobile-qa-tester") for w in ("Add to Home Screen", "Shortcuts", "real-iPhone checklist"))
    assert "Telegram and ntfy" in text("reliability-engineer")

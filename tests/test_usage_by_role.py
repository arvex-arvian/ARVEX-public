from datetime import datetime, timezone
from pathlib import Path

from scripts.usage_by_role import GROUPS, group_of, report, spend_by_role

NOW = datetime(2026, 10, 26, 0, 0, tzinfo=timezone.utc)
LINES = [
    "2026-10-25T23:00:00Z office-cost-300c-1-1-backend-developer-abc123",
    "2026-10-25T23:10:00Z office-cost-100c-2-1-approver-abc124",
    "2026-10-25T23:20:00Z office-cost-50c-3-1-qa-tester-abc125",
    "2026-10-25T23:30:00Z office-cost-50c-4-1-product-manager-abc126",
    "2026-10-24T10:00:00Z office-cost-999c-5-1-approver-abc127",  # older than the window
    "2026-10-25T23:40:00Z something-else",
]


def test_spend_by_role_only_counts_the_window():
    cents = spend_by_role(LINES, NOW, hours=24)
    assert cents == {"backend-developer": 300, "approver": 100, "qa-tester": 50, "product-manager": 50}


def test_groups():
    assert group_of("approver") == "Checking"
    assert group_of("ios-developer") == "Building"
    assert group_of("mobile-qa-tester") == "Testing"
    assert group_of("chief-operating-officer") == "Planning and other"


def test_report_shows_shares():
    text = report(spend_by_role(LINES, NOW, hours=24))
    assert "Total $5.00" in text
    assert "| Building | 3.00 | 60% |" in text
    assert "| approver | 1.00 | 20% |" in text


def test_report_when_nothing_ran():
    assert "No office spend" in report(spend_by_role([], NOW, hours=24))


def test_every_role_has_a_group():
    roles = {p.stem for p in Path(__file__).resolve().parents[1].joinpath(".claude/agents").glob("*.md")}
    grouped = set().union(*GROUPS.values())
    assert roles <= grouped, roles - grouped

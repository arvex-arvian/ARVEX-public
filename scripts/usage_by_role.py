"""Summarise the office's estimated Claude spend by role and by kind of work.

Reads "<created_at> <artifact name>" lines (the office-cost-<cents>c-<run>-<attempt>-<role>-<hex>
artifacts each role run uploads) on stdin and prints a short Markdown table for the last
--hours hours. The goal (epic #391) is that developers use most of it.
"""

from __future__ import annotations

import argparse
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone

_COST = re.compile(r"^office-cost-(\d+)c-\d+-\d+-(.+)-[0-9a-f]{6}$")

# Every role in .claude/agents belongs to one group (a test checks this); add new roles here.
GROUPS = {
    "Checking": {"approver", "security-reviewer", "code-reviewer"},
    "Testing": {"qa-tester", "mobile-qa-tester", "accessibility-specialist", "performance-engineer"},
    "Building": {"backend-developer", "frontend-developer", "voice-engineer", "ai-engineer", "ios-developer",
                 "integrations-engineer", "automation-engineer", "ml-engineer", "prototyper", "devops-engineer",
                 "reliability-engineer", "bug-fix-engineer"},
    "Planning and other": {"product-manager", "solution-architect", "tech-lead", "conversation-designer", "ui-designer",
                           "engineering-manager", "chief-operating-officer", "delivery-lead",
                           "release-manager", "technical-writer"},
    # Earning team: drafts and plans for Dilshan's freelance, shop and video work (docs/earning-team.md).
    "Earning": {"head-of-growth", "marketing-manager", "seo-listing-specialist", "copywriter", "content-creator",
                "sales-proposal-writer", "customer-success", "finance-pricing-analyst"},
}


def group_of(role: str) -> str:
    return next((g for g, roles in GROUPS.items() if role in roles), "Planning and other")


def spend_by_role(lines: list[str], now: datetime, hours: float) -> Counter[str]:
    cents: Counter[str] = Counter()
    for line in lines:
        created, _, name = line.strip().partition(" ")
        match = _COST.match(name)
        if not match:
            continue
        when = datetime.fromisoformat(created.replace("Z", "+00:00"))
        if now - when <= timedelta(hours=hours):
            cents[match.group(2)] += int(match.group(1))
    return cents


def report(cents: Counter[str]) -> str:
    total = sum(cents.values())
    if not total:
        return "No office spend recorded in this window."
    groups: Counter[str] = Counter()
    for role, c in cents.items():
        groups[group_of(role)] += c
    out = [f"Total ${total / 100:.2f}. Target: Building above 50%.", "", "| Work | $ | Share |", "| --- | --- | --- |"]
    out += [f"| {g} | {c / 100:.2f} | {c / total:.0%} |" for g, c in groups.most_common()]
    out += ["", "| Role | $ | Share |", "| --- | --- | --- |"]
    out += [f"| {r} | {c / 100:.2f} | {c / total:.0%} |" for r, c in cents.most_common()]
    return "\n".join(out)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--hours", type=float, default=24)
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    print(report(spend_by_role(sys.stdin.read().splitlines(), now, args.hours)))


if __name__ == "__main__":
    main()

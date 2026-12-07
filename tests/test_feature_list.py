import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import scripts.feature_list as feature_list
from scripts.feature_list import _same_list, is_feature, render, sections

NOW = datetime(2026, 10, 26, 12, tzinfo=timezone.utc)
OWNER = "arvex-arvian"


def issue(number, title, *labels, state="OPEN", author=OWNER, created=NOW, closed=None, reason=""):
    return {"number": number, "title": title, "state": state, "stateReason": reason,
            "createdAt": created.isoformat(), "closedAt": closed.isoformat() if closed else None,
            "author": {"login": author}, "labels": [{"name": label} for label in labels]}


def test_only_features_count():
    assert is_feature(issue(1, "Open in ARVEX's own window", "feature"), OWNER)
    assert is_feature(issue(2, "Idea: Morning briefing", "idea", author="github-actions[bot]"), OWNER)
    assert not is_feature(issue(3, "Idea: Fix the wake word", "idea", author="github-actions[bot]"), OWNER)
    assert is_feature(issue(12, "Idea: Docs by voice", "idea"), OWNER)  # a feature, whatever its first word
    assert is_feature(issue(13, "Idea: Bug report by voice", "idea"), OWNER)
    assert not is_feature(issue(4, "Idea: Polish captions", "idea"), OWNER)
    assert not is_feature(issue(5, "Idea: Clean up docs", "idea"), OWNER)
    assert not is_feature(issue(6, "Office: hire a bug fixer", "feature"), OWNER)
    assert not is_feature(issue(7, "Crash on start", "bug"), OWNER)
    assert not is_feature(issue(8, "Something", "feature", "documentation"), OWNER)
    assert not is_feature(issue(9, "Epic: Phase 2", "epic", "feature"), OWNER)
    assert not is_feature(issue(10, "Proposal: Phase 6 and later", "idea"), OWNER)
    assert not is_feature(issue(11, "No labels"), OWNER)


def test_strangers_tickets_are_never_listed():
    # The repo is public: anyone can open an issue with any title.
    assert not is_feature(issue(1, "Add my link", "feature", author="stranger"), OWNER)


def test_sections_sort_and_split():
    issues = [
        issue(1, "Old idea", "feature", created=NOW - timedelta(days=3)),
        issue(2, "New idea", "feature", created=NOW - timedelta(hours=1)),
        issue(3, "Being built", "feature", "in-progress"),
        issue(4, "In review", "feature", "in-review"),
        issue(5, "Shipped", "feature", state="CLOSED", closed=NOW - timedelta(days=1), reason="COMPLETED"),
        issue(6, "Shipped long ago", "feature", state="CLOSED", closed=NOW - timedelta(days=9), reason="COMPLETED"),
        issue(7, "Dropped", "feature", state="CLOSED", closed=NOW - timedelta(days=1), reason="NOT_PLANNED"),
    ]
    parts = sections(issues, OWNER, NOW)
    assert [i["number"] for i in parts["new"]] == [2, 1]
    assert [i["number"] for i in parts["building"]] == [3, 4]
    assert [i["number"] for i in parts["shipped"]] == [5]


def test_new_ideas_are_capped_at_ten():
    issues = [issue(n, f"Idea {n}", "feature", created=NOW - timedelta(minutes=n)) for n in range(1, 15)]
    assert [i["number"] for i in sections(issues, OWNER, NOW)["new"]] == list(range(1, 11))


def test_render_is_short_and_plain():
    issues = [issue(1, "Idea: Morning briefing by @someone [link](x)", "idea"),
              issue(2, "Feature: Timers", "feature", "in-progress")]
    body = render(sections(issues, OWNER, NOW), NOW)
    assert "- #1 Morning briefing by @​someone link(x)" in body
    assert "- #2 Timers" in body
    assert "Nothing shipped this week yet." in body
    assert "Updated 2026-10-26 12:00 UTC" in body


def test_unchanged_list_is_not_edited_again():
    parts = sections([issue(1, "Timers", "feature")], OWNER, NOW)
    assert _same_list(render(parts, NOW), render(parts, NOW + timedelta(hours=1)))
    other = sections([issue(2, "Music", "feature")], OWNER, NOW)
    assert not _same_list(render(parts, NOW), render(other, NOW))


class FakeGh:
    """Stands in for the gh CLI: answers issue list/view/create and records what changed."""

    def __init__(self, issues, body=""):
        self.issues, self.body, self.calls = issues, body, []

    def __call__(self, *args):
        self.calls.append(args)
        if args[:2] == ("issue", "list"):
            state = args[args.index("--state") + 1]
            return json.dumps([i for i in self.issues if i["state"].lower() == state])
        if args[:2] == ("issue", "view"):
            return json.dumps({"body": self.body})
        if args[:2] == ("issue", "create"):
            number = 899 + len([c for c in self.calls if c[:2] == ("issue", "create")])
            self.issues.append(issue(number, args[args.index("--title") + 1]))
            return f"https://github.com/o/r/issues/{number}\n"
        return ""

    def did(self, verb):
        return [c for c in self.calls if c[:2] == ("issue", verb)]


def run_main(monkeypatch, fake, pin_error=""):
    pins = []

    def fake_run(cmd, **kw):
        pins.append(cmd)
        return subprocess.CompletedProcess(cmd, 1 if pin_error else 0, "", pin_error)

    monkeypatch.setattr(feature_list, "gh", fake)
    monkeypatch.setattr(feature_list.subprocess, "run", fake_run)
    monkeypatch.setenv("GITHUB_REPOSITORY", f"{OWNER}/ARVEX")
    monkeypatch.setenv("OFFICE_OWNER", OWNER)  # the office runner exports its own; don't depend on it
    monkeypatch.setattr(sys, "argv", ["feature_list.py"])
    assert feature_list.main() == 0
    return pins


def test_creates_and_pins_the_list_when_missing(monkeypatch):
    fake = FakeGh([issue(1, "Timers", "feature")])
    pins = run_main(monkeypatch, fake)
    assert len(fake.did("create")) == 1 and not fake.did("close")
    assert pins[0][:3] == ["gh", "issue", "pin"] and pins[0][3] == "900"


def test_a_duplicate_list_is_closed(monkeypatch):
    # Another run created a list at the same moment: keep the oldest, close ours.
    fake = FakeGh([issue(1, "Timers", "feature")])
    real_call = fake.__call__

    def racing(*args):
        out = real_call(*args)
        if args[:2] == ("issue", "create"):
            fake.issues.append(issue(850, feature_list.TITLE, author="github-actions[bot]"))
        return out

    run_main(monkeypatch, racing)
    closed = fake.did("close")
    assert [c[2] for c in closed] == ["900"]


def test_an_unchanged_list_is_left_alone(monkeypatch):
    items = [issue(1, "Timers", "feature")]
    body = render(sections(items, OWNER, NOW), NOW)
    fake = FakeGh(items + [issue(50, feature_list.TITLE)], body=body)
    run_main(monkeypatch, fake)
    assert not fake.did("edit") and not fake.did("create")


def test_a_changed_list_is_edited_and_a_failed_pin_warns(monkeypatch, capsys):
    fake = FakeGh([issue(1, "Timers", "feature"), issue(50, feature_list.TITLE)], body="old list")
    run_main(monkeypatch, fake, pin_error="HTTP 403: Resource not accessible")
    assert fake.did("edit")[0][2] == "50"
    assert "::warning::Could not pin #50" in capsys.readouterr().out


def test_open_and_recently_closed_issues_are_read_separately(monkeypatch):
    fake = FakeGh([])
    monkeypatch.setattr(feature_list, "gh", fake)
    feature_list.read_issues("o/r", NOW)
    states = [c[c.index("--state") + 1] for c in fake.did("list")]
    assert states == ["open", "closed"]
    assert "closed:>=2026-10-18" in fake.did("list")[1]


def test_a_duplicate_left_by_an_earlier_race_is_closed_on_the_next_run(monkeypatch):
    items = [issue(1, "Timers", "feature")]
    body = render(sections(items, OWNER, NOW), NOW)
    fake = FakeGh(items + [issue(50, feature_list.TITLE), issue(51, feature_list.TITLE)], body=body)
    run_main(monkeypatch, fake)
    assert [c[2] for c in fake.did("close")] == ["51"]


def test_a_stray_office_owner_in_the_environment_does_not_hide_the_list(monkeypatch):
    # The office runner exports OFFICE_OWNER; the tests must not depend on it.
    monkeypatch.setenv("OFFICE_OWNER", "someone-else")
    fake = FakeGh([issue(1, "Timers", "feature"), issue(50, feature_list.TITLE)], body="old list")
    run_main(monkeypatch, fake)
    assert fake.did("edit")[0][2] == "50" and not fake.did("create")


def test_the_duplicate_check_searches_by_exact_title(monkeypatch):
    fake = FakeGh([issue(1, "Timers", "feature")])
    run_main(monkeypatch, fake)
    search = fake.did("list")[-1]
    assert search[search.index("--search") + 1] == f'"{feature_list.TITLE}" in:title'

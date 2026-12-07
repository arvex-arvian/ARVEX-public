"""Main red watch (#2278): what it reads with gh, what it files and pushes, and its workflow."""

import json
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path

import pytest

from scripts import main_red_watch as mrw

ROOT = Path(__file__).parent.parent
REC = json.loads((ROOT / "tests" / "fixtures" / "main_red_watch" / "runs.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
WORKFLOW = (ROOT / ".github" / "workflows" / "office-main-red.yml").read_text(encoding="utf-8")
SECURITY = (ROOT / ".github" / "workflows" / "security.yml").read_text(encoding="utf-8")


def listed(run):
    return {k: v for k, v in run.items() if k != "jobs"}


class FakeGh:
    def __init__(self, main=None, recent=None, prs=(), issues=(), log=None):
        self.main, self.recent, self.prs, self.issues, self.log = main or {}, recent or {}, list(prs), issues, log
        self.jobs = {r["databaseId"]: r["jobs"] for runs in [*self.main.values(), *self.recent.values()]
                     for r in runs}
        self.calls = []

    def __call__(self, *args, stdin=None):
        self.calls.append((args, stdin))
        if args[:2] == ("run", "list"):
            wf = {"ci.yml": "CI", "security.yml": "Security"}[args[args.index("--workflow") + 1]]
            runs = self.main.get(wf, []) if "--branch" in args else self.recent.get(wf, [])
            return json.dumps([listed(r) for r in runs])
        if args[:2] == ("run", "view") and "--log-failed" in args:
            if isinstance(self.log, Exception):
                raise self.log
            return self.log
        if args[:2] == ("run", "view"):
            return json.dumps({"jobs": self.jobs[int(args[2])]})
        if args[:2] == ("pr", "list"):
            return json.dumps(self.prs)
        if args[:2] == ("issue", "list"):
            return json.dumps(self.issues if args[args.index("--author") + 1] == "app/github-actions" else [])
        if args[:2] == ("issue", "create"):
            return "https://example.test/arvex/ARVEX/issues/2300\n"
        return ""

    def did(self, *verbs):
        return [c for c in self.calls if c[0][:2] == verbs]


@pytest.fixture
def pushes(monkeypatch):
    sent = []
    monkeypatch.setattr(mrw.usage_watch, "ntfy", lambda topic, text, title: sent.append((topic, text, title)) or True)
    return sent


def test_red_security_on_main_files_one_ticket_and_sends_one_push(monkeypatch, pushes):
    fake = FakeGh(main={"Security": [REC["security_red_main"]]}, log="\n".join(REC["security_log_failed"]))
    monkeypatch.setattr(mrw, "gh", fake)
    mrw.apply("arvex/ARVEX", mrw.make_plan("arvex/ARVEX", NOW), "topic", dry_run=False)
    [create] = fake.did("issue", "create")
    assert create[0][create[0].index("--title") + 1] == "Bug: main is red: Security / scan"
    assert [create[0][i + 1] for i, a in enumerate(create[0]) if a == "--label"] == ["bug", "priority: high"]
    assert "[B615:huggingface_unsafe_download]" in create[1]
    # The push: the check and the link only, never log text.
    assert pushes == [("topic", "Main is red: Security / scan\nhttps://example.test/arvex/ARVEX/issues/2300",
                       "ARVEX main is red")]


def test_a_failed_log_read_still_files_the_ticket(monkeypatch, pushes):
    fake = FakeGh(main={"Security": [REC["security_red_main"]]}, log=subprocess.CalledProcessError(1, "gh"))
    monkeypatch.setattr(mrw, "gh", fake)
    mrw.apply("arvex/ARVEX", mrw.make_plan("arvex/ARVEX", NOW), "", dry_run=False)
    [create] = fake.did("issue", "create")
    assert "Failing line: `unknown`" in create[1]


def test_still_red_with_its_ticket_open_sends_no_second_push(monkeypatch, pushes):
    mine = {"number": 2300, "title": "Bug: main is red: Security / scan", "url": "u", "comments": [],
            "body": "<!-- main-red-watch source=main run=70411 -->"}
    fake = FakeGh(main={"Security": [REC["security_red_main"]]}, issues=[mine])
    monkeypatch.setattr(mrw, "gh", fake)
    mrw.apply("arvex/ARVEX", mrw.make_plan("arvex/ARVEX", NOW), "topic", dry_run=False)
    assert not fake.did("issue", "create") and not fake.did("issue", "comment") and pushes == []


def test_green_again_comments_and_closes(monkeypatch, pushes):
    mine = {"number": 2300, "title": "Bug: main is red: Security / scan", "url": "u", "comments": [],
            "body": "<!-- main-red-watch source=main run=70411 -->"}
    fake = FakeGh(main={"Security": [REC["security_green_main"], REC["security_red_main"]]}, issues=[mine])
    monkeypatch.setattr(mrw, "gh", fake)
    mrw.apply("arvex/ARVEX", mrw.make_plan("arvex/ARVEX", NOW), "topic", dry_run=False)
    assert [c[0][2] for c in fake.did("issue", "comment")] == ["2300"]
    assert [c[0][2] for c in fake.did("issue", "close")] == ["2300"] and pushes == []


def test_pr_runs_and_cancelled_runs_on_main_are_not_main(monkeypatch):
    pr_event = {**REC["security_green_main"], "databaseId": 72000, "event": "pull_request",
                "createdAt": "2026-11-30T11:50:00Z"}
    cancelled = {**REC["security_green_main"], "databaseId": 72001, "conclusion": "cancelled",
                 "createdAt": "2026-11-30T11:55:00Z"}
    fake = FakeGh(main={"Security": [cancelled, pr_event, REC["security_red_main"]]})
    monkeypatch.setattr(mrw, "gh", fake)
    assert mrw.newest_on_main("arvex/ARVEX", "Security")["databaseId"] == 70411


def test_a_weekly_or_by_hand_security_run_is_not_main(monkeypatch):
    # Those runs scan every branch with Gitleaks, so a stale branch's finding must not read as "main is red".
    weekly = {**REC["security_red_main"], "databaseId": 72002, "event": "schedule", "createdAt": "2026-11-30T11:50:00Z"}
    by_hand = {**weekly, "databaseId": 72003, "event": "workflow_dispatch", "createdAt": "2026-11-30T11:55:00Z"}
    fake = FakeGh(main={"Security": [by_hand, weekly, REC["security_green_main"]]})
    monkeypatch.setattr(mrw, "gh", fake)
    assert mrw.newest_on_main("arvex/ARVEX", "Security")["databaseId"] == 71890
    fake = FakeGh(main={"Security": [weekly]})
    monkeypatch.setattr(mrw, "gh", fake)
    assert mrw.newest_on_main("arvex/ARVEX", "Security") is None


def test_ci_on_main_is_its_scheduled_run_and_a_red_one_is_left_to_nightly_guard(monkeypatch, pushes):
    # #2372: a push to main starts no CI run, so an old push run (or a manual one) must not stand in for main.
    nightly = {**REC["ci_red_main"], "databaseId": 72010, "event": "schedule", "createdAt": "2026-11-30T01:30:00Z"}
    manual = {**nightly, "databaseId": 72012, "event": "workflow_dispatch", "createdAt": "2026-11-30T11:50:00Z"}
    old_push = {**REC["ci_red_main"], "databaseId": 72011, "conclusion": "success", "createdAt": "2026-11-30T11:40:00Z",
                "jobs": [{"databaseId": 6, "name": "test (ubuntu-latest, 3.12, smoke)", "status": "completed",
                          "conclusion": "success"}]}
    issue = {"number": 7, "title": "Bug: main is red: CI / test", "url": "https://example.test/issues/7",
             "body": "<!-- main-red-watch source=main run=71002 -->", "comments": []}
    fake = FakeGh(main={"CI": [manual, old_push, nightly]}, issues=[issue])
    monkeypatch.setattr(mrw, "gh", fake)
    assert mrw.newest_on_main("arvex/ARVEX", "CI")["databaseId"] == 72010
    mrw.apply("arvex/ARVEX", mrw.make_plan("arvex/ARVEX", NOW), "topic", dry_run=False)
    assert not fake.did("issue", "create") and not fake.did("issue", "close") and pushes == []
    fake = FakeGh(main={"CI": [old_push]})
    monkeypatch.setattr(mrw, "gh", fake)
    assert mrw.newest_on_main("arvex/ARVEX", "CI") is None


def test_a_pr_run_with_no_branch_is_matched_by_its_head_commit(monkeypatch, capsys):
    # Gitea may leave a PR run's branch empty: the PR's head commit still finds it.
    gitea_run = {"databaseId": 7, "status": "completed", "conclusion": "failure", "event": "pull_request",
                 "headBranch": "", "headSha": "abc123", "createdAt": "2026-11-30T10:00:00Z", "url": "r7",
                 "jobs": [{"name": "scan", "conclusion": "failure"}]}
    fake = FakeGh(recent={"Security": [gitea_run]})
    monkeypatch.setattr(mrw, "gh", fake)
    found = mrw.failing_on_prs("arvex/ARVEX", "Security", {"office/issue-9": 9, "abc123": 9}, NOW)
    assert [r["pr"] for r in found] == [9]
    assert "Security: 1 open PR(s) with a finished run in 24 h, from 1 run(s) read." in capsys.readouterr().out


def test_open_prs_are_known_by_branch_and_head_commit(monkeypatch):
    fake = FakeGh(prs=[{"number": 9, "headRefName": "office/issue-9", "headRefOid": "abc123"}])
    monkeypatch.setattr(mrw, "gh", fake)
    seen = []
    monkeypatch.setattr(mrw, "failing_on_prs", lambda repo, wf, heads, now: seen.append(heads) or [])
    mrw.make_plan("arvex/ARVEX", NOW)
    assert seen[0] == {"office/issue-9": 9, "abc123": 9}


def test_a_still_red_mark_from_someone_else_does_not_silence_the_watch(monkeypatch):
    stranger = {"author": {"login": "someone"}, "body": "<!-- main-red-watch still-red -->"}
    bot = {"author": {"login": "github-actions"}, "body": "ok"}
    mine = {"number": 2300, "title": "Bug: main is red: Security / scan", "url": "u", "comments": [stranger, bot],
            "body": "<!-- main-red-watch source=main run=70411 -->"}
    fake = FakeGh(issues=[mine])
    monkeypatch.setattr(mrw, "gh", fake)
    monkeypatch.setenv("OFFICE_OWNER", "dilshan")
    [found] = mrw.open_tickets("arvex/ARVEX")
    assert found["comments"] == [bot]


def test_the_plan_tells_the_workflow_how_many_actions_there_are(monkeypatch, tmp_path):
    fake = FakeGh(main={"Security": [REC["security_green_main"]]})
    monkeypatch.setattr(mrw, "gh", fake)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    assert mrw.main(["plan", str(tmp_path / "plan.json")]) == 0
    assert (tmp_path / "out").read_text(encoding="utf-8") == "actions=0\n"


def test_only_each_open_prs_newest_run_in_24_hours_counts(monkeypatch):
    def pr_run(rid, branch, conclusion, created):
        return {"databaseId": rid, "status": "completed", "conclusion": conclusion, "event": "pull_request",
                "headBranch": branch, "createdAt": created, "url": f"r{rid}",
                "jobs": [{"name": "scan", "conclusion": conclusion}]}
    recent = [pr_run(1, "office/issue-1", "failure", "2026-11-30T10:00:00Z"),
              pr_run(2, "office/issue-1", "success", "2026-11-30T11:00:00Z"),  # fixed since: not failing
              pr_run(3, "office/issue-2", "failure", "2026-11-29T10:00:00Z"),  # older than 24 h
              pr_run(4, "office/issue-3", "failure", "2026-11-30T09:00:00Z"),
              pr_run(5, "closed-branch", "failure", "2026-11-30T09:00:00Z")]  # no open PR
    fake = FakeGh(recent={"Security": recent})
    monkeypatch.setattr(mrw, "gh", fake)
    heads = {"office/issue-1": 1, "office/issue-2": 2, "office/issue-3": 3}
    assert [r["pr"] for r in mrw.failing_on_prs("arvex/ARVEX", "Security", heads, NOW)] == [3]


def test_a_look_alike_title_from_someone_else_is_not_the_watchs(monkeypatch):
    fake = FakeGh(issues=[{"number": 5, "title": "Bug: main is red: CI / test", "body": "", "comments": []}])
    monkeypatch.setattr(mrw, "gh", fake)
    monkeypatch.setenv("OFFICE_OWNER", "dilshan")
    assert [t["number"] for t in mrw.open_tickets("arvex/ARVEX")] == [5]
    authors = [c[0][c[0].index("--author") + 1] for c in fake.did("issue", "list")]
    assert authors == ["app/github-actions", "dilshan"]


def test_a_failed_read_of_runs_fails_the_watch_instead_of_reading_as_green(monkeypatch):
    def broken(*args, stdin=None):
        raise subprocess.CalledProcessError(1, "gh")
    monkeypatch.setattr(mrw, "gh", broken)
    with pytest.raises(subprocess.CalledProcessError):
        mrw.make_plan("arvex/ARVEX", NOW)


def test_the_watch_runs_after_ci_and_security_and_every_10_minutes():
    assert "workflows: [CI, Security]" in WORKFLOW and "types: [completed]" in WORKFLOW
    assert 'cron: "*/10 * * * *"' in WORKFLOW
    assert "group: office-main-red\n  cancel-in-progress: false" in WORKFLOW


def test_only_the_filing_job_may_write_and_see_the_push_topic():
    plan, file = re.split(r"\n  file:\n", WORKFLOW.split("\njobs:\n", 1)[1])
    assert "permissions: { contents: read, actions: read, issues: read, pull-requests: read }" in plan
    assert "write" not in plan and "secrets." not in plan
    assert "permissions: { contents: read, issues: write }" in file and "secrets.NTFY_TOPIC" in file


def test_the_filing_job_starts_only_when_the_plan_has_actions():
    plan, file = re.split(r"\n  file:\n", WORKFLOW.split("\njobs:\n", 1)[1])
    assert "actions: ${{ steps.decide.outputs.actions }}" in plan and "id: decide" in plan
    assert "if: needs.plan.outputs.actions != '0'" in file


def test_the_security_scan_runs_on_every_push_to_main():
    on = SECURITY.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    assert "  push:\n    branches: [main]\n" in on

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

WORKFLOWS = sorted((Path(__file__).parent.parent / ".github" / "workflows").glob("*.yml"))


def test_autopilot_is_never_compared_exactly():
    # The OFFICE_AUTOPILOT repo variable was saved as "true\r", so an exact comparison
    # is always false and the workflow's automatic runs are silently skipped (#432, #467).
    exact = re.compile(r"vars\.OFFICE_AUTOPILOT\s*[!=]=")
    found = [f"{w.name}:{n}" for w in WORKFLOWS
             for n, line in enumerate(w.read_text(encoding="utf-8").splitlines(), 1) if exact.search(line)]
    assert WORKFLOWS and not found, f"use startsWith(vars.OFFICE_AUTOPILOT, 'true') instead: {found}"



def test_every_caller_of_the_review_desk_grants_what_it_needs():
    # A called workflow can't have more permissions than its caller, and GitHub rejects the whole
    # run if a nested job asks for more (#503: the desk starts CI and reads checks).
    needed = ("contents: write", "pull-requests: write", "issues: write", "actions: write", "checks: read")
    callers = []
    for w in WORKFLOWS:
        # Each job is a block starting at a two-space-indented "name:" line.
        for job in re.split(r"\n(?=  [a-z][a-z0-9_-]*:\n)", w.read_text(encoding="utf-8")):
            if "uses: ./.github/workflows/office-review.yml" not in job:
                continue
            callers.append(f"{w.name}:{job.split(':', 1)[0].strip()}")
            perms = re.search(r"^    permissions: \{(.*)\}$", job, re.M)
            assert perms, f"{callers[-1]} sets no permissions"
            missing = [n for n in needed if n not in perms.group(1)]
            assert not missing, f"{callers[-1]} must grant {missing}"
    assert len(callers) >= 5, callers


def test_no_office_workflow_parks_work_for_dilshan():
    # Dilshan doesn't fix PRs by hand: "left for Dilshan" stalled 7 PRs for a day (2026-10-26).
    found = [w.name for w in WORKFLOWS if "left for Dilshan" in w.read_text(encoding="utf-8")]
    assert not found, found


def test_every_office_job_has_a_time_limit():
    # 6 Nov (#1431): a role job sat in checkout for 110+ minutes and held a runner slot, because
    # no office job had timeout-minutes. Jobs that only call a reusable workflow can't set one.
    unlimited = []
    count = 0
    for w in WORKFLOWS:
        if not w.name.startswith("office"):
            continue
        for name, job in jobs(w):
            if re.search(r"^    uses:", job, re.M):
                continue
            count += 1
            limit = re.search(r"^    timeout-minutes: (\d+)$", job, re.M)
            if not limit or int(limit.group(1)) <= 0:
                unlimited.append(f"{w.name}:{name}")
    assert count >= 30, count
    assert not unlimited, f"add a positive timeout-minutes to: {unlimited}"


def test_conflict_fixer_tries_a_plain_merge_before_a_developer():
    text = (WORKFLOWS[0].parent / "office-conflicts.yml").read_text(encoding="utf-8")
    assert text.index("id: plain") < text.index("role: backend-developer")
    assert "steps.plain.outputs.done != 'true'" in text
    attributes = (WORKFLOWS[0].parent.parent.parent / ".gitattributes").read_text(encoding="utf-8")
    assert "docs/VOICE_COMMANDS.md merge=union" in attributes  # append-style pages still union merge
    assert ".env.example merge=union" not in attributes  # #2218: built from config.d/, so a clash is a real one


def test_a_stalled_release_can_not_block_releases_again():
    # 27 Oct (#991): release roles on Haiku failed every try, a crashed writer left Release 0.0.9
    # open with no review, and the conflict fixer skipped release branches, so nothing went out.
    root = Path(__file__).parent.parent
    role = (root / ".github" / "actions" / "role" / "action.yml").read_text(encoding="utf-8")
    assert "haiku" not in role, "no office role runs on Haiku"
    release = (root / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "--head \"$branch\" --state open" in release, "the release PR is found by its branch"
    # ...and only a same-repo one: a fork PR on a branch of the same name must never reach the review desk.
    assert "select(.headRepositoryOwner.login == env.GITHUB_REPOSITORY_OWNER)" in release
    assert '-q .head.repo.full_name)" != "$GITHUB_REPOSITORY"' in release
    assert ".office/scripts/release_notes.py" in release
    assert "if: ${{ !cancelled() && needs.technical-writer.outputs.pr_number" in release
    conflicts = (root / ".github" / "workflows" / "office-conflicts.yml").read_text(encoding="utf-8")
    assert 'startswith("release/")' in conflicts


# ---------------------------------------------------------------- the office on our own Gitea (#123)

ROOT = Path(__file__).parent.parent
ACTIONS = ROOT / ".github" / "actions"
ON_GITEA = "if: github.server_url != 'https://github.com'"
CHECKOUT = 'ref: "${{ github.event.repository.default_branch }}"'
USE_GH = "bash .office-gh/scripts/gitea/use-gh.sh && rm -rf .office-gh"
GH_CALL = re.compile(r"(?<![\w./-])gh (api|pr|issue|run|workflow|label|release)\b|scripts/\w+\.py|outside_activity\.py")
GH_ACTIONS = ("actions/review-since", "actions/ci-result", "actions/start-ci")


def jobs(path):
    """(name, text) per job of a workflow file."""
    body = path.read_text(encoding="utf-8").split("\njobs:\n", 1)[1]
    return [(m.group(1), m.group(0)) for m in re.finditer(r"^  ([a-z][a-z0-9_-]*):\n(?:(?!  [a-z]).*\n?)*", body, re.M)]


def steps(job_text):
    if "\n    steps:\n" not in job_text:
        return []
    return re.split(r"\n      - ", "\n" + job_text.split("\n    steps:\n", 1)[1])[1:]


def calls_gh(step):
    if re.search(r"^(\s*)uses:|^uses:", step, re.M) and not re.search(r"^\s*run:|^run:", step, re.M):
        return any(a in step for a in GH_ACTIONS)
    return bool(GH_CALL.search(step))


def test_every_job_that_calls_gh_gets_the_stand_in_from_the_default_branch_first():
    # On Gitea `gh` would talk to github.com: each job takes scripts/gitea/gh from the default branch (never a
    # PR's checkout) before its first gh call, and does nothing extra on GitHub.
    found = []
    for w in WORKFLOWS:
        if w.name == "office-dashboard.yml":  # skips itself on Gitea (no Pages there)
            continue
        for name, text in jobs(w):
            listed = steps(text)
            if not any(calls_gh(s) for s in listed):
                continue
            found.append(f"{w.name}:{name}")
            first = listed[0]
            assert first.startswith(ON_GITEA) and "actions/checkout@" in first, f"{w.name}:{name}"
            assert f"{CHECKOUT}, path: .office-gh, sparse-checkout: scripts" in first, f"{w.name}:{name}"
            # Only the checkout's own retries (#1496) may come between it and the stand-in.
            use_gh = next(i for i, s in enumerate(listed) if s.startswith(f"{ON_GITEA}\n        run: {USE_GH}"))
            assert all("steps.office-gh" in s.split("\n", 1)[0] for s in listed[1:use_gh]), f"{w.name}:{name}"
            assert not any(calls_gh(s) for s in listed[:use_gh]), f"{w.name}:{name}"
    assert len(found) >= 35, found


def checkout_retries(text):
    """The Gitea checkout steps of scripts/ in a job, with the steps between them."""
    listed = steps(text)
    end = next(i for i, s in enumerate(listed) if USE_GH in s)
    return listed[:end]


def test_conflict_check_retries_the_gitea_checkout_and_names_a_checkout_failure():
    # #1496: 2 of 56 runs went red on a brief "repository not found" from Gitea when checking out scripts/.
    check = dict(jobs(WORKFLOWS[0].parent / "conflict-check.yml"))["check"]
    retry = checkout_retries(check)
    checkouts = [s for s in retry if "actions/checkout@" in s]
    assert len(checkouts) == 3
    assert all(f"{CHECKOUT}, path: .office-gh, sparse-checkout: scripts" in s for s in checkouts)
    # The first two tries may fail without failing the job; each next try runs only after a failed one, after a wait.
    assert [s.count("continue-on-error: true") for s in checkouts] == [1, 1, 0]
    assert "if: github.server_url != 'https://github.com' && steps.office-gh.outcome == 'failure'" in checkouts[1]
    assert "if: github.server_url != 'https://github.com' && steps.office-gh-2.outcome == 'failure'" in checkouts[2]
    waits = [s for s in retry if "sleep" in s]
    assert len(waits) == 2 and all("rm -rf .office-gh && sleep" in s for s in waits)
    assert retry.index(waits[0]) < retry.index(checkouts[1]) < retry.index(waits[1]) < retry.index(checkouts[2])
    # A run that still can't check out says so, so nobody reads it as a merge conflict.
    last = retry[-1]
    assert last.startswith("if: failure() && steps.office-gh-3.outcome == 'failure'")
    assert "checkout failure" in last and "not a merge conflict" in last and "exit 1" in last


def test_every_security_scanner_runs_even_when_an_earlier_one_fails():
    # #1496: only the second pip-audit had !cancelled(), so a red Gitleaks or pip-audit skipped the scanners after it.
    scan = steps(dict(jobs(WORKFLOWS[0].parent / "security.yml"))["scan"])
    by_name = {re.match(r"name: (.*)", s).group(1): s for s in scan if s.startswith("name: ")}
    assert "if: ${{ !cancelled() }}" in by_name["Install the scanners"]
    assert "id: scanners" in by_name["Install the scanners"]
    scanners = [n for n in by_name if n.startswith(("pip-audit", "Bandit"))]
    assert len(scanners) == 6, scanners  # #2138: the optional train and TV locks are audited too
    for name in scanners:
        # Skipped only when the scanners could not be installed: then "command not found" would hide the real cause.
        assert "if: ${{ !cancelled() && steps.scanners.outcome == 'success' }}" in by_name[name], name
    # Nothing new is skipped: Bandit still skips only B310 at medium severity and up.
    assert "bandit -q -r arvex scripts -ll --skip B310\n" in by_name["Bandit"]


def test_office_ci_starts_ci_on_every_same_repo_pr_not_only_office_branches():
    # #1246: pushes with the office's token start no workflows on any branch, so feature/ and the rest need it too.
    text = (WORKFLOWS[0].parent / "office-ci.yml").read_text(encoding="utf-8")
    assert "headRepositoryOwner.login" in text  # a fork's branch still can't be dispatched
    assert 'startswith("office/")' not in text


@pytest.mark.parametrize("path", [".github/workflows/office-ci.yml", ".github/actions/start-ci/action.yml"])
def test_a_cancelled_ci_run_is_not_coverage(path):
    # #1246: Gitea lists a run's jobs when it queues it, so a cancelled run shows "test (…)" checks that never ran.
    text = (ROOT / path).read_text(encoding="utf-8")
    assert 'select(.name | startswith("test (")) | select(.conclusion != "cancelled")' in text


def test_the_dashboard_does_nothing_on_gitea():
    gate = dict(jobs(WORKFLOWS[0].parent / "office-dashboard.yml"))["gate"]
    assert "    if: github.server_url == 'https://github.com'\n" in gate  # publish needs the gate, so it skips too


def test_bot_logins_come_from_one_list():
    sys.path.insert(0, str(ROOT / "scripts"))
    import office_bots
    texts = {p: p.read_text(encoding="utf-8") for p in [*WORKFLOWS, *ACTIONS.rglob("*.yml")]}
    # jq filters read OFFICE_BOTS (set by use-gh.sh from scripts/office_bots.py), never one fixed login.
    exact = [f"{p.name}:{n}" for p, t in texts.items() for n, line in enumerate(t.splitlines(), 1)
             if re.search(r'login\s*==\s*"github-actions(\[bot\])?"', line)]
    assert not exact, exact
    # Job conditions can't read OFFICE_BOTS, so they name Gitea's logins; the list must be office_bots' own.
    gitea = '["' + '", "'.join(sorted(office_bots.GITEA_BOTS)) + '"]'
    for t in texts.values():
        for line in t.splitlines():
            if re.search(r"(actor|login) [!=]= 'github-actions\[bot\]'", line):
                assert f"fromJSON('{gitea}')" in line or f"fromJSON('{gitea}')" in t.split(line, 1)[1][:400], line
            assert "arvex-bot" not in line or f"fromJSON('{gitea}')" in line or "gitea-actions, arvex-bot" in line, line
    assert "office_bots.py" in texts[WORKFLOWS[0].parent / "office-ideas.yml"]
    assert "office_bots.py --is-bot" in texts[WORKFLOWS[0].parent / "office.yml"]


def test_no_job_goes_to_a_macos_runner_that_doesnt_exist():
    # Our server has no macOS runner, so a plain macos-latest job waits forever and ties up its ticket.
    guard = "(github.server_url == 'https://github.com' || contains(vars.OFFICE_RUNNER_LABELS, 'macos-latest'))"
    found = [(w.name, line) for w in WORKFLOWS for line in w.read_text(encoding="utf-8").splitlines()
             if "runs-on:" in line and "macos-latest" in line]
    assert {name for name, _ in found} == {"office.yml", "office-review.yml"}
    for name, line in found:
        assert f"&& {guard} && 'macos-latest' || 'ubuntu-latest'" in line, name
    manager = (WORKFLOWS[0].parent / "office-manager.yml").read_text(encoding="utf-8")
    assert "OFFICE_RUNNER_LABELS: ${{ vars.OFFICE_RUNNER_LABELS }}" in manager
    assert "OFFICE_MAX_WAITING_RUNS: ${{ vars.OFFICE_MAX_WAITING_RUNS }}" in manager


DESK = "office-review.yml"


def test_one_review_desk_per_pr_on_gitea():
    callers = 0
    for w in WORKFLOWS:
        for name, text in jobs(w):
            if f"uses: ./.github/workflows/{DESK}" not in text:
                continue
            callers += 1
            group = re.search(r"^    concurrency:\n      group: (.*)\n      cancel-in-progress: false$", text, re.M)
            assert group, f"{w.name}:{name} has no desk queue"
            assert group.group(1).startswith("${{ " + ON_GITEA[4:] + " && format('review-desk-{0}'")
            assert "format('review-desk-run-{0}', github.run_id)" in group.group(1)  # GitHub: unchanged
    assert callers >= 5
    labels = (WORKFLOWS[0].parent / "role-labels.yml").read_text(encoding="utf-8")
    assert "format('role-{0}-{1}', github.event.label.name" in labels


def test_one_review_per_commit_and_no_tests_rerun_by_reviewers_on_gitea():
    desk = (WORKFLOWS[0].parent / DESK).read_text(encoding="utf-8")
    by_job = dict(jobs(WORKFLOWS[0].parent / DESK))
    # The desk stops on a commit that already has a verdict.
    assert "--any-verdict" in by_job["scope"] and "reviewed: ${{ steps.done.outputs.reviewed }}" in by_job["scope"]
    for role in ("code-reviewer", "security-reviewer", "qa-tester"):
        text = by_job[role]
        assert "needs.scope.outputs.reviewed != 'true'" in text, role
        # A reviewer that already reviewed this commit isn't run; its must_fix is read back.
        assert "      - id: role\n        if: steps.since.outputs.same != 'true'\n" in text, role
        assert "steps.since.outputs.same == 'true' && steps.since.outputs.must_fix ||" in text, role
        assert "${{ env.CI_NOTE" in text, role
    since = (ACTIONS / "review-since" / "action.yml").read_text(encoding="utf-8")
    assert '[ "$ROLE" != approver ]' in since and "--role \"$ROLE\"" in since
    assert 'echo "same=$same"' in since
    # On Gitea the reviewers' tools have no pytest or ruff, and QA installs nothing.
    tools = re.search(r"REVIEW_TOOLS: >-\n    \$\{\{ github.server_url != 'https://github.com'\n    && '([^']*)'", desk)
    assert tools and "pytest" not in tools.group(1) and "ruff" not in tools.group(1)
    assert by_job["qa-tester"].count("if: github.server_url == 'https://github.com' && hashFiles(") == 2
    # One runner slot: the approver reads CI once and gives no verdict while it runs.
    assert "wait_seconds: ${{ github.server_url != 'https://github.com' && '0' || '900' }}" in by_job["approver"]
    assert 'echo "wait=true"' in by_job["approver"]
    label = "      - name: Label the verdict\n        if: steps.mechanical.outputs.wait != 'true'\n"
    assert label in by_job["approver"]
    revise = (WORKFLOWS[0].parent / "office-revise.yml").read_text(encoding="utf-8")
    assert "Don''t run the checks yourself" in revise


def test_revise_stops_after_two_rounds_on_one_head_pushed_nothing():
    """#1989: the second no-push round on the same head labels the PR waiting-on-dilshan, once, from the fix job."""
    text = (WORKFLOWS[0].parent / "office-revise.yml").read_text(encoding="utf-8")
    pushed = text.split("      - id: pushed\n")[1].split("\n  moved:")[0]
    nothing = pushed.split('echo "pushed=false"')[1]
    assert 'contains($h)' in nothing and '-ge 2 ]' in nothing
    assert nothing.index("--add-label waiting-on-dilshan") < nothing.index("it waits for Dilshan (#1989)")
    assert "--add-label waiting-on-dilshan" not in pushed.split('echo "pushed=false"')[0]  # never after a push
    fix = text.split("\n  fix:\n")[1].split("\n  moved:")[0]
    assert "issues: write" in fix and "pull-requests: write" in fix
    # #1989 review: only after a developer step that really ran; the approver's ask is linked; no false promise
    assert nothing.index('"$ROLE" != "success"') < nothing.index("--add-label waiting-on-dilshan")
    assert "ROLE: ${{ steps.role.outcome }}" in pushed
    assert "uses: ./.office/.github/actions/role\n        id: role" in text
    assert "The approver's latest ask: ${ask:-not found}" in nothing and 'contains("CHANGES REQUESTED")' in nothing
    assert "removing the waiting-on-dilshan label" not in text
    assert "::warning::#$PR: couldn't read the comments" in nothing


def test_revise_skips_a_moved_pr_green_and_still_fails_on_a_real_error():
    # A PR that moved after it was picked is a normal race. It used to end the job with exit 1, so
    # three in a row turned the run red and tripped the health check (#1005).
    text = (WORKFLOWS[0].parent / "office-revise.yml").read_text(encoding="utf-8")
    assert "exit 1" not in text
    assert text.count("exit 0; fi") >= 2 + 3  # autopilot, quiet, budget; before; head
    before = text.split("      - id: before\n")[1].split("      - uses:")[0].split("      - if:")[0]
    # The marker comment (which uses up a try) goes up only after the moved check, with go=true.
    assert before.index("exit 0; fi") < before.index('echo "go=true"') < before.index("gh pr comment")
    # The role and the push check run only when the marker went up; its errors still fail the job.
    assert "- if: steps.before.outputs.go == 'true'\n        uses: ./.office/.github/actions/role" in text
    assert "if: always() && steps.before.outputs.go == 'true'" in text
    assert "continue-on-error" not in text
    # The recheck steps after the head check wait for the head it found.
    recheck = text.split("\n  recheck:\n")[1].split("\n  # Pushes and labels")[0]
    after = recheck.split("      - id: head\n")[1]
    steps = re.split(r"\n(?=      - )", after)[1:]
    assert steps and all("steps.head.outputs.sha != ''" in s for s in steps), steps


def test_gitea_never_changes_a_role_s_model():
    # Nothing here picks a model by host (PR #992): the rules are the same on GitHub and Gitea.
    for p in [*WORKFLOWS, *ACTIONS.rglob("*.yml")]:
        for line in p.read_text(encoding="utf-8").splitlines():
            assert not ("server_url" in line and "MODEL" in line), f"{p.name}: {line}"


def test_auto_merge_merges_directly_on_gitea_only_when_approved_and_green():
    text = (WORKFLOWS[0].parent / "office-automerge.yml").read_text(encoding="utf-8")
    assert '[ "$GITHUB_SERVER_URL" = https://github.com ] && gh pr merge "$pr" --repo "$REPO" --auto' in text
    assert 'if [ "$state" = "CLEAN" ] && [ "$gate" = "success" ] && [ "$ci" = green ]; then' in text
    assert '--match-head-commit "$head"' in text


# On Gitea the repo belongs to the arvex org while Dilshan signs in as dilshan, so a person check against the
# repository owner skipped every one of his labels and runs (Part of #123). The person is OFFICE_OWNER there.
OWNER_EXPR = "(vars.OFFICE_OWNER || github.repository_owner)"
OWNER_ENV = "  OFFICE_OWNER: ${{ vars.OFFICE_OWNER || github.repository_owner }}\n"
PERSON_SCRIPTS = ("office_manager.py", "feature_list.py", "outside_activity.py", "platform_safety.py",
                  "security_alerts.py", "security_audit.py", "triage_action.py")


def test_no_person_check_uses_the_bare_repository_owner():
    for w in WORKFLOWS:
        text = w.read_text(encoding="utf-8")
        for n, line in enumerate(text.splitlines(), 1):
            bare = line.replace(OWNER_EXPR, "").replace(OWNER_ENV.strip(), "")
            assert "github.repository_owner" not in bare, f"{w.name}:{n}: use {OWNER_EXPR}"
            # $GITHUB_REPOSITORY_OWNER is only for "the PR's head repo is ours", never for a person.
            if "REPOSITORY_OWNER" in bare:
                assert "headRepositoryOwner" in bare, f"{w.name}:{n}: use $OFFICE_OWNER for a person"
        # A workflow that compares a person in the shell, or runs a script that does, sets OFFICE_OWNER.
        if "$OFFICE_OWNER" in text or any(s in text for s in PERSON_SCRIPTS) or "role: delivery-lead" in text:
            assert f"\nenv:\n{OWNER_ENV}" in text or OWNER_ENV in text.split("\njobs:\n", 1)[0], w.name
    # The repo-ownership checks stay on the repository owner.
    automerge = (WORKFLOWS[0].parent / "office-automerge.yml").read_text(encoding="utf-8")
    assert automerge.count('.headRepositoryOwner.login == "\'"$GITHUB_REPOSITORY_OWNER"\'"') == 2
    office = (WORKFLOWS[0].parent / "office.yml").read_text(encoding="utf-8")
    assert '[ "$author" != "$OFFICE_OWNER" ] && [ "$queued_by" != "$OFFICE_OWNER" ]' in office
    assert f"github.event.sender.login == {OWNER_EXPR} && github.event.label.name == 'office'" in office


def test_person_scripts_read_the_owner_from_office_bots():
    for name in PERSON_SCRIPTS:
        text = (ROOT / "scripts" / name).read_text(encoding="utf-8")
        assert "office_bots.owner(repo)" in text, name
        assert 'owner = repo.split("/")[0]' not in text, name


def test_role_label_from_the_queue_bot_only_for_growth_roles_on_listed_milestones():
    text = (WORKFLOWS[0].parent / "role-labels.yml").read_text(encoding="utf-8")
    cond = re.search(r"^  role:\n(?:.*\n)*?    if: >-\n((?:      .*\n)+)", text, re.M).group(1)
    assert "github.event.sender.login == (vars.OFFICE_OWNER || github.repository_owner) ||" in cond
    # The bot: its own login, issues only, growth roles only, a milestone Dilshan listed.
    assert "vars.OFFICE_QUEUE_BOT != '' && github.event.sender.login == vars.OFFICE_QUEUE_BOT" in cond
    assert "github.event_name == 'issues' && !github.event.issue.pull_request" in cond
    for role in ("head-of-growth", "marketing-manager", "content-creator", "copywriter", "seo-listing-specialist",
                 "sales-proposal-writer", "customer-success", "finance-pricing-analyst"):
        assert f'"role: {role}"' in cond
    for role in ("approver", "security-reviewer", "code-reviewer", "qa-tester", "backend-developer"):
        assert f"role: {role}" not in cond
    assert "vars.OFFICE_BOT_QUEUE_MILESTONES != '' && github.event.issue.milestone.title != ''" in cond
    listed = "contains(format(',{0},', vars.OFFICE_BOT_QUEUE_MILESTONES), "
    assert listed + "format(',{0},', github.event.issue.milestone.title))" in cond
    # Closed issues count too: the hand-over labels recently closed Earning tickets without reopening them.
    assert "issue.state" not in cond
    # start-ci (the approver on a PR) stays owner-only.
    start_ci = re.search(r"^  start-ci:\n((?:    .*\n|\n)+?)  role:", text, re.M).group(1)
    assert "OFFICE_QUEUE_BOT" not in start_ci


def _jobs(text):
    # Each job is a block starting at a two-space-indented "name:" line; the first block is the header.
    return re.split(r"\n(?=  [a-z][a-z0-9_-]*:\n)", text)


def test_every_job_that_checks_out_on_gitea_can_read_the_repo():
    # #1254: conflict-check set only pull-requests and issues. Gitea's token then has no code access,
    # so the checkout of scripts/ got "repository not found" (git exit 128) on every run.
    found = []
    for w in WORKFLOWS:
        text = w.read_text(encoding="utf-8")
        top = re.search(r"^permissions:(.*?)(?=^\S)", text, re.M | re.S)
        top_perms = top.group(1) if top else None
        for job in _jobs(text):
            if ".office-gh" not in job:
                continue
            own = re.search(r"^    permissions: \{(.*)\}$", job, re.M)
            perms = own.group(1) if own else top_perms
            if perms is None:
                continue  # no permissions block: the token keeps its default access
            if "contents:" not in perms:
                found.append(f"{w.name}:{job.split(':', 1)[0].strip()}")
    assert not found, f"these jobs check out the repo without contents access: {found}"


def test_approval_gate_can_post_its_status_on_gitea():
    # #1254: Gitea has no "statuses" permission; posting a commit status needs write on the code,
    # so a read-only token got HTTP 403 for every PR. The status stays a write on statuses on GitHub.
    text = (WORKFLOWS[0].parent / "approval-gate.yml").read_text(encoding="utf-8")
    top = re.search(r"^permissions:(.*?)(?=^\S)", text, re.M | re.S).group(1)
    assert "contents: write" in top and "statuses: write" in top
    # The job still never checks out a pull request's code.
    assert "pull_request_target" in text and "github.event.pull_request.head" not in text


def test_conflict_fixer_jobs_after_find_skip_when_nothing_was_picked():
    # #1254: with no PR to fix, resolve was skipped but start-ci and approver (a matrix built from "[]")
    # ended as failure on Gitea, and follow-up started three workflows for nothing.
    text = (WORKFLOWS[0].parent / "office-conflicts.yml").read_text(encoding="utf-8")
    jobs = {j.split(":", 1)[0].strip(): j for j in _jobs(text)}
    for name in ("resolve", "start-ci", "approver", "follow-up"):
        assert "needs.find.outputs.prs != '[]'" in jobs[name], name
        assert "needs.find.outputs.prs != ''" in jobs[name], name
    assert "needs: [find, resolve, approver]" in jobs["follow-up"]


# ---------------------------------------------------------------- the fast lane for merges (#1328)

FAST_RUNNER = "runs-on: ${{ vars.OFFICE_FAST_RUNNER || 'ubuntu-latest' }}"
FAST_JOBS = {("office-review.yml", "approver"), ("office-conflicts.yml", "approver"), ("office-revise.yml", "recheck"),
             ("approval-gate.yml", "gate"), ("office-automerge.yml", "automerge"),
             # the short bookkeeping steps (#1432): each takes seconds, so none waits behind a builder
             ("office-review.yml", "scope"), ("office-review.yml", "start-ci"),
             ("office-review-pr.yml", "scope"), ("office-review-pr.yml", "follow-up"),
             ("office-conflicts.yml", "start-ci"), ("office-conflicts.yml", "follow-up"),
             ("office-ci.yml", "start-ci"), ("role-labels.yml", "start-ci"), ("office-revise.yml", "follow-up")}


def test_only_the_short_steps_use_the_fast_lane():
    found = {(w.name, name) for w in WORKFLOWS for name, text in jobs(w) if FAST_RUNNER in text}
    assert found == FAST_JOBS


def test_the_fast_lane_always_falls_back_to_a_runner_that_exists():
    # A job on a label no runner has waits for ever, so the label is only ever the variable, never written down.
    for w in WORKFLOWS:
        text = w.read_text(encoding="utf-8")
        assert "office-fast" not in text, w.name
        assert text.count("vars.OFFICE_FAST_RUNNER") == text.count(FAST_RUNNER), w.name


# ---------------------------------------------------------------- the light lane on the free Oracle runners (#2293)

LIGHT_RUNNER = "runs-on: ${{ vars.OFFICE_LIGHT_RUNNER || 'ubuntu-latest' }}"
# Only jobs that run no PR code and install no packages: the runners have 1 GB and are not ephemeral.
LIGHT_JOBS = {("conflict-check.yml", "check"), ("labels.yml", "labels")}


def test_only_the_small_trusted_jobs_use_the_light_lane():
    found = {(w.name, name) for w in WORKFLOWS for name, text in jobs(w) if LIGHT_RUNNER in text}
    assert found == LIGHT_JOBS


def test_the_light_lane_always_falls_back_to_a_runner_that_exists():
    # Same rule as the fast lane: an unset variable or offline Oracle runner must not leave a job on a dead label.
    for w in WORKFLOWS:
        text = w.read_text(encoding="utf-8")
        assert "oracle-light" not in text, w.name
        assert text.count("vars.OFFICE_LIGHT_RUNNER") == text.count(LIGHT_RUNNER), w.name


def test_the_light_lane_doc_names_the_image_its_jobs_need():
    # Both light jobs need node (actions/checkout) and python3 (use-gh.sh); a slim image turns every
    # conflict check red in a way that looks like a real conflict (#2390, review of #2391).
    doc = (ROOT / "docs" / "automation.md").read_text(encoding="utf-8")
    row = next(line for line in doc.splitlines() if line.startswith("| `OFFICE_LIGHT_RUNNER` |"))
    label = "`oracle-light:docker://docker.gitea.com/runner-images:ubuntu-latest`"
    for needed in ("same Docker image as `ubuntu-latest`", label, "`node`", "`python3`"):
        assert needed in row, needed


def _release_manager_step(name):
    """The text of one step of release.yml's release-manager job."""
    job = dict(jobs(WORKFLOWS[0].parent / "release.yml"))["release-manager"]
    return next(s for s in steps(job) if s.startswith(f"name: {name}\n"))


def test_release_manager_may_run_what_its_brief_and_task_ask_for():
    # #1245, run 13100: the AI was refused the changelog build, stopped without pushing, and ended green.
    job = dict(jobs(WORKFLOWS[0].parent / "release.yml"))["release-manager"]
    tools = re.search(r'allowed_tools: "(.*)"', job).group(1).split(",")
    brief = (ROOT / ".claude" / "agents" / "release-manager.md").read_text(encoding="utf-8")
    assert "python scripts/changelog_fragments.py --build" in brief
    for python in ("python", "python3"):
        assert f"Bash({python} scripts/changelog_fragments.py --build:*)" in tools
        assert f"Bash({python} -m pytest:*)" in tools
    # Only the build: no other mode of the script, and no python or scripts in general.
    assert not [t for t in tools if "changelog_fragments" in t and "--build" not in t]
    assert not [t for t in tools if re.fullmatch(r"Bash\(python3?( scripts/[^ ]*)?(:\*)?\)", t)]
    assert {"Bash(git:*)", "Bash(ruff:*)", "Bash(pip install -r:*)"} <= set(tools)


def test_release_manager_checks_its_branch_right_after_the_ai_run():
    job = dict(jobs(WORKFLOWS[0].parent / "release.yml"))["release-manager"]
    listed = steps(job)
    role = next(i for i, s in enumerate(listed) if "role: release-manager" in s)
    assert listed[role + 1] == _release_manager_step("Check the release branch was pushed")
    assert "if:" not in listed[role + 1].split("run:", 1)[0], "the check runs on every path that reaches it"


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs bash")
def test_release_manager_fails_when_its_branch_was_not_pushed(tmp_path):
    step = _release_manager_step("Check the release branch was pushed")
    script = textwrap.dedent(step.split("run: |\n", 1)[1])
    remote, clone = tmp_path / "remote.git", tmp_path / "clone"

    def git(*args):
        subprocess.run(["git", *args], cwd=clone if clone.exists() else tmp_path, check=True, capture_output=True)

    def check():
        return subprocess.run(["bash", "-e", "-c", script], cwd=clone, capture_output=True, text=True,
                              env={**os.environ, "VERSION": "0.0.13"})

    git("init", "-q", "--bare", str(remote))
    git("clone", "-q", str(remote), str(clone))
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "main")
    git("branch", "release/0.0.13")  # run 13100: made locally, never pushed
    # Other refs that must not count: the old release, and a name that only ends the same way.
    git("push", "-q", "origin", "HEAD:refs/heads/fork/release/0.0.13", "HEAD:refs/heads/release/0.0.12")

    stopped = check()
    assert stopped.returncode == 1 and "::error::" in stopped.stdout and "release/0.0.13" in stopped.stdout

    git("push", "-q", "origin", "release/0.0.13")
    assert check().returncode == 0


# ---------------------------------------------------------------- office models and effort (#1217)

_spec = importlib.util.spec_from_file_location("office_model", ACTIONS / "role" / "office_model.py")
office_model = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(office_model)

OPUS, SONNET = "claude-opus-5-5", "claude-sonnet-5-5"
AEDT = timezone(timedelta(hours=11))
LAST_MINUTE = datetime(2026, 11, 9, 7, 59, 59, tzinfo=AEDT)
END = datetime(2026, 11, 9, 8, 0, tzinfo=AEDT)
ROLE_NAMES = sorted(f.stem for f in (ROOT / ".claude" / "agents").glob("*.md"))
LIVE = {"OFFICE_MODEL": SONNET}  # what the office's variables hold today


def issues(**by_number):
    """A fake reader: {'n5': {...}} serves issue 5, and anything else fails like a bad API call."""
    def read(number):
        return by_number[f"n{number}"]
    return read


def labelled(*names, **extra):
    return {"labels": [{"name": n} for n in names], **extra}


def model(role="backend-developer", light=False, ticket="", env=None, now=END, read=None):
    return office_model.pick_model(role, light, ticket, LIVE if env is None else env, now, read or issues())[0]


def test_the_all_opus_window_ends_mon_9_nov_8am_melbourne():
    assert office_model.ALL_OPUS_UNTIL == datetime(2026, 11, 8, 21, 0, tzinfo=timezone.utc)
    assert office_model.ALL_OPUS_MODEL == OPUS and office_model.ALL_OPUS_EFFORT == "max"


@pytest.mark.parametrize("role", ROLE_NAMES)
def test_before_the_date_every_role_is_opus_at_max_effort(role):
    # The approver gets its pick through OFFICE_STRONG_MODEL, so a Sonnet there must not win either.
    env = {"OFFICE_MODEL": SONNET, "OFFICE_STRONG_MODEL": SONNET, "OFFICE_LIGHT_MODEL": SONNET}
    assert model(role, light=True, env=env, now=LAST_MINUTE) == OPUS
    assert model(role, env={}, now=LAST_MINUTE) == OPUS
    assert office_model.pick_effort({}, LAST_MINUTE) == "max"


def test_the_window_reads_no_labels():
    def fails(number):
        raise AssertionError("no API call is needed in the window")
    assert model(ticket="5", now=LAST_MINUTE, read=fails) == OPUS


@pytest.mark.parametrize("role", ["backend-developer", "code-reviewer", "security-reviewer", "qa-tester",
                                  "mobile-qa-tester", "product-manager", "head-of-growth", "content-creator",
                                  "technical-writer", "delivery-lead", "tech-lead", "release-manager"])
def test_from_the_date_on_the_normal_variables_are_back(role):
    assert model(role, now=END) == SONNET
    assert model(role, env={"OFFICE_MODEL": "claude-x-1"}, now=END) == "claude-x-1"
    assert office_model.pick_effort(LIVE, END) == ""


def test_the_repo_defaults_need_no_variable():
    assert model(env={}) == SONNET and model("qa-tester", env={}) == SONNET
    assert model(light=True, env={}) == SONNET, "light work never falls back to Opus"
    assert model("approver", env={}) == OPUS, "no pick means the strong merge gate"
    assert model(ticket="5", env={}, read=issues(n5=labelled("opus"))) == OPUS


def test_an_opus_ticket_runs_on_the_strong_model_and_others_do_not():
    read = issues(n5=labelled("feature", "opus"), n6=labelled("feature"))
    assert model(ticket="5", read=read) == OPUS
    assert model(ticket="6", read=read) == SONNET
    assert model(ticket="5", env={"OFFICE_STRONG_MODEL": "claude-y-1"}, read=read) == "claude-y-1"
    assert model(ticket="", read=read) == SONNET


def test_a_fix_round_on_an_opus_ticket_is_never_light():
    read = issues(n9=labelled(pull_request={"merged": False}, body="Closes #5"), n5=labelled("opus"))
    assert model(ticket="9", light=True, read=read) == OPUS
    assert model(light=True, env={"OFFICE_LIGHT_MODEL": "claude-z-1"}) == "claude-z-1"


def test_a_pr_counts_through_its_ticket_or_its_own_label():
    pr = {"pull_request": {"merged": False}}
    read = issues(n5=labelled("opus"), n6=labelled(), n7=labelled("opus", **pr, body=""),
                  n8=labelled(**pr, body="Fixes #6.\n\nPart of #5"), n10=labelled(**pr, body="Closes #6"),
                  n11=labelled(body="Closes #5"))
    assert office_model.is_opus(7, read) and office_model.is_opus(8, read)
    assert not office_model.is_opus(10, read)
    assert not office_model.is_opus(11, read), "only a PR counts through what it closes"


def test_a_pr_never_reads_more_than_a_few_tickets():
    assert office_model.linked_tickets(" ".join(f"closes #{n}" for n in range(20))) == [0, 1, 2, 3, 4]
    assert office_model.linked_tickets("closes #3, closes #3") == [3]
    assert office_model.linked_tickets(None) == []


def test_a_label_that_cant_be_read_keeps_the_run_going_on_the_normal_model(capsys):
    assert model(ticket="5", read=issues()) == SONNET
    assert "::warning::" in capsys.readouterr().err


def test_office_effort_wins_on_both_sides_of_the_date_and_a_bad_value_is_ignored(capsys):
    assert office_model.pick_effort({"OFFICE_EFFORT": "High "}, LAST_MINUTE) == "high"
    assert office_model.pick_effort({"OFFICE_EFFORT": "xhigh"}, END) == "xhigh"
    assert office_model.pick_effort({"OFFICE_EFFORT": "turbo"}, LAST_MINUTE) == "max"
    assert office_model.pick_effort({"OFFICE_EFFORT": "turbo"}, END) == ""
    assert "::warning::" in capsys.readouterr().err


def run_picker(**env):
    script = ROOT / ".github" / "actions" / "role" / "office_model.py"
    # Role runs give Claude its own MAX_TURNS, and developers run these tests inside that environment.
    return subprocess.run([sys.executable, "-I", str(script)], capture_output=True, text=True,
                          env={**os.environ, "OFFICE_MODEL": "", "OFFICE_EFFORT": "", "MAX_TURNS": "", **env})


def test_the_script_prints_what_the_action_reads():
    done = run_picker(ROLE="qa-tester", OFFICE_EFFORT="high", MAX_TURNS="25")
    assert done.returncode == 0, done.stderr
    lines = done.stdout.splitlines()
    assert len(lines) == 3 and lines[0].startswith("model=claude-") and lines[1] == "effort=high"
    assert lines[2] == "max_turns=25"
    assert "Model pick for qa-tester" in done.stderr


def test_a_bad_model_name_stops_the_run(monkeypatch, capsys):
    monkeypatch.setattr(office_model, "ALL_OPUS_UNTIL", END - timedelta(days=3650))
    monkeypatch.setattr(sys, "argv", ["office_model.py"])
    monkeypatch.setenv("ROLE", "qa-tester")
    monkeypatch.setenv("OFFICE_MODEL", "rm -rf /")
    monkeypatch.setenv("MAX_TURNS", "25")  # a good one, so only the model name can stop it
    assert office_model.main() == 1
    assert "::error::Model name" in capsys.readouterr().err


def role_steps(path):
    """Each step of a workflow that runs the role action, as text."""
    steps = re.split(r"\n(?=      - )", path.read_text(encoding="utf-8"))
    return [s for s in steps if "actions/role\n" in s]


def test_every_workflow_that_runs_a_role_passes_the_effort():
    users = [w for w in WORKFLOWS if role_steps(w)]
    assert len(users) >= 11
    for w in users:
        assert "OFFICE_EFFORT: ${{ vars.OFFICE_EFFORT }}" in w.read_text(encoding="utf-8"), w.name


def test_the_end_date_is_set_in_one_place_only():
    text_files = [*WORKFLOWS, *ACTIONS.rglob("*.yml"), *ACTIONS.rglob("*.sh")]
    assert not [p.name for p in text_files if "ALL_OPUS" in p.read_text(encoding="utf-8")]


def test_each_job_log_shows_its_model_and_effort():
    action = (ACTIONS / "role" / "action.yml").read_text(encoding="utf-8")
    assert 'runs on model $model, effort ${effort:-default}' in action
    assert 'echo "--effort $effort"' in action, "the GitHub action gets it too"
    assert action.count("EFFORT: ${{ steps.brief.outputs.effort }}") == 2, "the Max run and the API fallback"


def test_only_planning_building_and_fixing_follow_the_opus_label():
    named = {}
    for w in WORKFLOWS:
        for step in role_steps(w):
            role = re.search(r"^\s+role: (.+)$", step, re.M).group(1)
            ticket = re.search(r"^\s+ticket: (.+)$", step, re.M)
            named[(w.name, role)] = ticket.group(1) if ticket else None
    expected = {
        ("office.yml", "product-manager"): "${{ env.ISSUE }}",
        ("office.yml", "solution-architect"): "${{ env.ISSUE }}",
        ("office.yml", "${{ fromJSON(needs.product-manager.outputs.plan).designer }}"): "${{ env.ISSUE }}",
        ("office.yml", "${{ fromJSON(needs.product-manager.outputs.plan).developer }}"): "${{ env.ISSUE }}",
        ("office-review.yml", "${{ inputs.developer }}"): "${{ inputs.pr_number }}",
        ("office-review.yml", "code-reviewer"): "${{ inputs.pr_number }}",
        ("office-review.yml", "security-reviewer"): "${{ inputs.pr_number }}",
        ("office-review.yml", "${{ inputs.qa_role }}"): "${{ inputs.pr_number }}",
        ("office-revise.yml", "backend-developer"): "${{ matrix.pr.number }}",
        ("role-labels.yml", "${{ steps.role.outputs.name }}"):
            "${{ steps.reviewer.outputs.builds == 'true' && env.NUMBER || '' }}",
    }
    assert {k: v for k, v in named.items() if v} == expected
    for role in ("code-reviewer", "security-reviewer", "${{ inputs.qa_role }}"):
        assert named[("office-review.yml", role)] == "${{ inputs.pr_number }}", "reviewers follow opus (#1935)"
    assert named[("office-review.yml", "approver")] is None
    assert named[("office-conflicts.yml", "backend-developer")] is None
    assert named[("office-ideas.yml", "product-manager")] is None, "ideas stay on the normal model"


REVIEWERS = ("code-reviewer", "security-reviewer", "qa-tester", "mobile-qa-tester")
PR = {"pull_request": {"merged": False}}


@pytest.mark.parametrize("role", REVIEWERS)
def test_reviewers_follow_the_opus_label_of_the_pr_or_its_ticket(role):
    read = issues(n9=labelled("opus", **PR, body=""), n8=labelled(**PR, body="Closes #5"), n5=labelled("opus"),
                  n7=labelled(**PR, body="Closes #6"), n6=labelled("feature"))
    assert model(role, ticket="9", read=read) == OPUS
    assert model(role, ticket="8", read=read) == OPUS
    assert model(role, ticket="7", read=read) == SONNET


@pytest.mark.parametrize("role", REVIEWERS)
def test_reviewers_stay_on_sonnet_when_nothing_says_opus(role):
    def broken(number):
        raise OSError("no network")
    assert model(role, ticket="9", read=issues(n9=labelled("feature", **PR, body=""))) == SONNET
    assert model(role, ticket="9", read=broken) == SONNET, "unreadable labels: today's rule, no error"
    assert model(role, light=True, ticket="9", read=issues(n9=labelled("docs", **PR, body=""))) == SONNET
    fable = issues(n9=labelled("model: fable", **PR, body=""))
    assert model(role, ticket="9", read=fable) == SONNET, "the Fable trial label never moves a reviewer"
    assert model(role, ticket="9", read=issues(n9=labelled("model: fable", "opus", **PR, body=""))) == OPUS


def test_light_runs_and_docs_prs_without_opus_stay_on_sonnet():
    read = issues(n9=labelled("report", **PR, body="Closes #5"), n5=labelled("documentation"))
    assert model("backend-developer", light=True, ticket="9", read=read) == SONNET
    assert model("technical-writer", ticket="9", read=read) == SONNET
    assert model("backend-developer", ticket="", read=read) == SONNET


def test_a_role_by_label_follows_opus_only_when_it_builds():
    text = (WORKFLOWS[0].parent / "role-labels.yml").read_text(encoding="utf-8")
    case = re.search(r"^\s+(.*)\) echo \"builds=true\"", text, re.M).group(1)
    assert "*-developer" in case and "*-engineer" in case
    for role in ("code-reviewer", "security-reviewer", "qa-tester", "approver", "head-of-growth", "content-creator"):
        assert role not in case


def test_the_security_review_has_no_model_override_left():
    for name in ("office-review.yml", "role-labels.yml"):
        text = (WORKFLOWS[0].parent / name).read_text(encoding="utf-8")
        assert "'security-reviewer' && steps.since" not in text
        assert "OFFICE_MODEL || 'claude-opus-5-5'" not in text, "the cheaper model defaults to Sonnet"


def test_every_approver_on_a_pr_gets_the_per_pr_pick():
    for name in ("office-revise.yml", "office-conflicts.yml", "role-labels.yml"):
        text = (WORKFLOWS[0].parent / name).read_text(encoding="utf-8")
        assert "uses: ./.office/.github/actions/approver-model" in text, name
        assert "OFFICE_STRONG_MODEL: ${{ steps.model.outputs.model" in text, name
        # The pick runs scripts/approver_model.py from the same checkout.
        assert "sparse-checkout: \".github/actions\\n.claude/agents\\nscripts\"" in text, name
    review = (WORKFLOWS[0].parent / "office-review.yml").read_text(encoding="utf-8")
    assert '--opus "$opus"' in review and "OFFICE_STRONG_MODEL: ${{ steps.scope.outputs.model }}" in review
    action = (ACTIONS / "approver-model" / "action.yml").read_text(encoding="utf-8")
    assert '--opus "$opus"' in action and "|| opus=true" in action, "an unreadable ticket keeps the strong gate"


def test_the_opus_label_is_created_with_the_others():
    labels = (WORKFLOWS[0].parent / "labels.yml").read_text(encoding="utf-8")
    assert "gh label create opus --repo" in labels


def test_every_role_run_with_a_ticket_has_the_gitea_gh_first():
    # The role action reads the ticket's opus label with gh before Claude Code is installed, so on Gitea
    # the stand-in must already be on PATH; without it the architect and designer quietly ran on Sonnet.
    role_with_ticket = re.compile(r"uses: \./\.office/\.github/actions/role\n(?: {8,}\S.*\n)*? {10}ticket: ")
    checked = []
    for w in WORKFLOWS:
        for job in re.split(r"\n(?=  [a-z][a-z0-9_-]*:\n)", w.read_text(encoding="utf-8")):
            for step in role_with_ticket.finditer(job):
                checked.append(f"{w.name}:{job.split(':', 1)[0].strip()}")
                stand_in = job.find("bash .office-gh/scripts/gitea/use-gh.sh")
                assert 0 <= stand_in < step.start(), f"{checked[-1]} sets up the Gitea gh after its role run"
    assert len(checked) >= 7, checked


def test_higher_effort_gets_more_turns_up_to_the_cap():
    assert office_model.scale_turns(25, "max") == 75
    assert office_model.scale_turns(30, "max") == 90, "every reviewer still gets three times its turns"
    assert office_model.scale_turns(30, "xhigh") == 60
    assert office_model.scale_turns(25, "high") == 25
    assert office_model.scale_turns(25, "") == 25
    assert office_model.scale_turns(80, "max") == 90, "a developer run still ends inside the runners' 2 hours"
    assert office_model.scale_turns(60, "xhigh") == 90
    assert office_model.scale_turns(120, "max") == 120, "a workflow's own higher limit is never lowered"


def test_a_short_job_keeps_its_own_turn_limit():
    assert office_model.scale_turns(15, "max") == 15
    assert office_model.scale_turns(19, "xhigh") == 19
    assert office_model.scale_turns(20, "max") == 60, "the product manager's 20 is still raised"


def test_a_raised_turn_limit_still_ends_inside_its_jobs_own_timeout():
    # At up to a minute a turn, as TURN_CAP assumes, a role run must stop on its turn limit before its job's own
    # timeout-minutes: a cancelled outside watch posts no digest, so the next hour runs the same items again.
    # The checkouts and the Claude Code install count against that timeout too.
    setup_minutes = 5
    checked = []
    for w in WORKFLOWS:
        for name, job in jobs(w):
            timeout = re.search(r"^    timeout-minutes: (\d+)$", job, re.M)
            for step in (s for s in steps(job) if timeout and "actions/role\n" in s):
                checked.append(f"{w.name}:{name}")
                turns = re.search(r'^ +max_turns: "(\d+)"$', step, re.M)
                assert turns, f"{checked[-1]} has a timeout, so it sets its own max_turns"
                limit = office_model.scale_turns(int(turns.group(1)), "max")
                minutes = int(timeout.group(1))
                assert limit <= minutes - setup_minutes, f"{checked[-1]}: {limit} turns in a {minutes}-minute job"
    assert "office-outside-watch.yml:watch" in checked, checked


def test_the_picker_prints_the_raised_turn_limit():
    done = run_picker(ROLE="qa-tester", OFFICE_EFFORT="max", MAX_TURNS="25")
    assert done.returncode == 0, done.stderr
    assert done.stdout.splitlines()[2] == "max_turns=75"


@pytest.mark.parametrize("turns", ["", "lots", "25\nmodel=claude-x-1", "0"])
def test_a_turn_limit_that_is_not_a_whole_number_of_1_or_more_stops_the_run(turns):
    done = run_picker(ROLE="qa-tester", MAX_TURNS=turns)
    assert done.returncode == 1 and done.stdout == "", "nothing reaches GITHUB_OUTPUT"
    assert "::error::max_turns must be a whole number of 1 or more." in done.stderr


def test_every_turn_limit_in_the_role_action_uses_the_raised_number():
    action = (ACTIONS / "role" / "action.yml").read_text(encoding="utf-8")
    assert 'echo "--max-turns ${turns:-$MAX_TURNS}"' in action
    assert action.count("MAX_TURNS: ${{ steps.brief.outputs.max_turns }}") == 2
    assert action.count("MAX_TURNS: ${{ inputs.max_turns }}") == 1, "only the step that picks it reads the input"


def test_a_fable_trial_ticket_runs_on_fable_and_the_approver_does_not():
    mod = office_model
    read = issues(n5=labelled("feature", "model: fable", "opus"),
                  n9=labelled(pull_request={"merged": False}, body="Closes #5"))
    assert model(ticket="5", read=read) == mod.FABLE
    assert model(ticket="9", light=True, read=read) == mod.FABLE
    assert model(role="approver", ticket="5", read=read) != mod.FABLE


def test_a_pr_with_its_own_fable_label_runs_on_fable():
    read = issues(n6=labelled("opus"), n9=labelled("model: fable", pull_request={"merged": False}, body="Closes #6"))
    assert model(ticket="9", light=True, read=read) == office_model.FABLE


def test_a_fable_ticket_that_cant_be_read_falls_back_to_the_normal_model(capsys):
    def read(number):
        raise subprocess.SubprocessError("gh failed")
    assert model(ticket="5", read=read) == SONNET
    assert "::warning::" in capsys.readouterr().err


def test_a_linked_ticket_that_cant_be_read_keeps_the_prs_own_label(capsys):
    pr = {"pull_request": {"merged": False}, "body": "Closes #99999"}
    read = issues(n9=labelled("opus", **pr), n8=labelled("model: fable", **pr))
    assert model(ticket="9", read=read) == OPUS, "a typo in Closes must not drop the PR's opus label"
    assert model(ticket="8", read=read) == office_model.FABLE
    assert "#99999" in capsys.readouterr().err
    with pytest.raises(KeyError):  # --opus-ticket still fails, so the merge gate stays on the strong model
        office_model.is_opus(8, read)


def test_approval_gate_queues_per_pr_so_runs_dont_cancel_other_prs():
    # #1658: one shared group cancelled other PRs' queued gate runs and left their job context red for hours.
    text = (WORKFLOWS[0].parent / "approval-gate.yml").read_text(encoding="utf-8")
    found = re.search(r"concurrency:\s*group:\s*(.+)\s*cancel-in-progress:\s*(\S+)", text)
    assert found.group(1).strip() == (
        "${{ github.event_name == 'pull_request_target' && format('approval-gate-{0}', "
        "github.event.pull_request.number) || 'approval-gate-sweep' }}"
    ), "PR events queue per PR, every sweep falls back to one shared queue"
    assert found.group(2) == "false", "a running gate must not stop between reading comments and posting"
    # A PR event gates only its own PR, so parallel PR queues never post over each other's PRs.
    assert "PR: ${{ github.event.pull_request.number }}" in text
    assert re.search(r'if \[ -n "\$\{PR:-\}" \]; then\s+prs=\$PR\s+else\s+prs=\$\(gh pr list', text)

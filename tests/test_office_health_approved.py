"""Why an approved PR with a green Approval gate hasn't merged, read the way the mergers read it (#1555)."""

from scripts.office_health import FIX_WORKFLOWS, TIMERS, evidence_line, pile_report, pr_state, signal_key, track
from scripts.office_health_rules import TICKET_AFTER
from tests.test_office_health import NOW, approver, pr


def status(context, state):
    return {"__typename": "StatusContext", "context": context, "state": state}


def approved(*checks, labels=("ready-to-merge",), minutes_ago=90, **kw):
    return pr(comments=[approver("APPROVE", minutes_ago=minutes_ago)], labels=labels, tests=None, **kw) | {
        "statusCheckRollup": [status("Approval gate", "SUCCESS"), *checks]}


CI_GREEN = status("CI / test (ubuntu-latest, 3.12) (pull_request)", "SUCCESS")


def test_the_gate_jobs_own_red_context_and_a_hung_role_job_do_not_hold_a_ready_pr():
    # The rollup #1548 and #1546 still show: the gate status is green, but the gate job's pull_request_target
    # context stayed red and "Role on label" never finished. Neither blocks the merge queue or the auto-merge,
    # yet the health check said "other checks failed" and started nothing.
    s = pr_state(approved(CI_GREEN, status("Approval gate / gate (pull_request_target)", "FAILURE"),
                          status("Role on label / role (pull_request)", "PENDING")), NOW)
    assert s.reasons == ["approved and every check green for 1.5 h, not merged"] and s.fixes == {"automerge"}


def test_failed_ci_is_named_and_reported_at_once():
    s = pr_state(approved(status("CI / test (ubuntu-latest, 3.12) (pull_request)", "FAILURE"), minutes_ago=5), NOW)
    assert s.reasons == ["approved, but CI failed on this commit"] and not s.fixes
    assert signal_key(f"- #1 PR 1: {s.reasons[0]}") == "approved PRs not merging"


def test_ci_still_pending_gets_a_reason_after_the_wait():
    hung = status("CI / test (ubuntu-latest, 3.12) (pull_request)", "PENDING")
    s = pr_state(approved(hung), NOW)
    assert s.reasons == ["approved, but CI is still pending after 1.5 h"] and not s.fixes
    assert signal_key(f"- #1 PR 1: {s.reasons[0]}") == "approved PRs not merging"
    assert not pr_state(approved(hung, minutes_ago=5), NOW).reasons
    running = {"__typename": "CheckRun", "name": "test (ubuntu-latest, 3.12)", "workflowName": "CI",
               "status": "IN_PROGRESS", "conclusion": ""}
    assert pr_state(approved(running), NOW).reasons == ["approved, but CI is still pending after 1.5 h"]


def test_no_ci_on_the_head_starts_office_ci():
    s = pr_state(approved(status("Role on label / role (pull_request)", "SUCCESS")), NOW)
    assert s.reasons == ["approved, but CI has not run on this commit for 1.5 h"] and s.fixes == {"ci"}
    # main() starts FIX_WORKFLOWS[fix]: office-ci.yml, which the office's own token may start.
    assert FIX_WORKFLOWS["ci"] == "office-ci.yml" and TIMERS["office-ci.yml"][1]


def test_a_green_pr_the_mergers_skip_says_why():
    # Both the merge queue and the auto-merge only pick PRs with ready-to-merge.
    s = pr_state(approved(CI_GREEN, labels=()), NOW)
    assert s.reasons == ["approved and green for 1.5 h, but the approver's verdict step never added ready-to-merge, "
                         "so nothing merges it"]
    assert not s.fixes
    # The auto-merge's first step clears changes-requested on an approved head, so starting it is the fix.
    s = pr_state(approved(CI_GREEN, labels=("ready-to-merge", "changes-requested")), NOW)
    assert s.reasons == ["approved and green for 1.5 h, but still labelled changes-requested"]
    assert s.fixes == {"automerge"}
    # #835: changes-requested and no ready-to-merge at all. The auto-merge adds ready-to-merge as it clears it.
    s = pr_state(approved(CI_GREEN, labels=("changes-requested",)), NOW)
    assert s.reasons == ["approved and green for 1.5 h, but still labelled changes-requested"]
    assert s.fixes == {"automerge"}


def test_a_missing_ready_to_merge_label_raises_its_own_signal_and_ticket():
    # No safe fix adds the label (that would be a new merger), so it gets its own ticket naming the step that
    # should have added it, instead of hiding in "approved PRs not merging" with no fix and no owner.
    line = pile_report([pr_state(approved(CI_GREEN, labels=()), NOW)])[1]
    other = pile_report([pr_state(approved(CI_GREEN), NOW)])[1]
    assert signal_key(line) == "approved PRs missing the ready-to-merge label"
    assert signal_key(other) == "approved PRs not merging"
    state: dict = {}
    for _ in range(TICKET_AFTER - 1):
        state, due = track(state, [line, other], NOW)
        assert not due
    state, due = track(state, [line, other], NOW)
    assert due == ["approved PRs missing the ready-to-merge label", "approved PRs not merging"]
    assert evidence_line(line) == ("#1: approved and green for 1.5 h, but the approver's verdict step never added "
                                   "ready-to-merge, so nothing merges it")


def run(conclusion, started, workflow="CI"):
    return {"__typename": "CheckRun", "name": "test (ubuntu-latest, 3.12)", "workflowName": workflow,
            "status": "COMPLETED", "conclusion": conclusion, "startedAt": f"2026-11-12T{started}:00Z"}


def test_ci_is_read_by_its_newest_try_and_a_cancelled_one_does_not_count():
    # The mergers read the newest try of each job and skip cancelled runs, so this head merges.
    tries = (run("FAILURE", "10:00"), run("SUCCESS", "10:30"), run("CANCELLED", "10:40"))
    s = pr_state(approved(*tries[::-1]), NOW)
    assert s.reasons == ["approved and every check green for 1.5 h, not merged"] and s.fixes == {"automerge"}
    # A newer failure after an older pass is still red.
    s = pr_state(approved(run("SUCCESS", "10:00"), run("FAILURE", "10:30")), NOW)
    assert s.reasons == ["approved, but CI failed on this commit"]
    # A head whose only CI run was cancelled has no CI result.
    assert pr_state(approved(run("CANCELLED", "10:00")), NOW).fixes == {"ci"}


def test_a_test_job_from_another_workflow_is_not_ci():
    s = pr_state(approved(run("SUCCESS", "10:00", workflow="Lint")), NOW)
    assert s.reasons == ["approved, but CI has not run on this commit for 1.5 h"] and s.fixes == {"ci"}


def test_a_conflict_still_comes_first():
    s = pr_state(approved(status("CI / test (x) (pull_request)", "FAILURE"), mergeable="CONFLICTING"), NOW)
    assert s.reasons == ["merge conflict"] and not s.fixes

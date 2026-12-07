"""#2177: what one pull request puts on the runners. 170 test jobs were queued and nothing merged on 27 Nov, with
each PR head running every Python version, sometimes twice (the pull_request run and the office's dispatch).

These pin the exact workflow expressions: change a test together with the expression it names."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FLOWS = ROOT / ".github" / "workflows"
CI = (FLOWS / "ci.yml").read_text(encoding="utf-8")
OFFICE_CI = (FLOWS / "office-ci.yml").read_text(encoding="utf-8")
START_CI = (ROOT / ".github" / "actions" / "start-ci" / "action.yml").read_text(encoding="utf-8")
COVERED = 'select(.head_sha == "\'"$%s"\'") | select(.status != "completed" or .conclusion != "cancelled")'


# A full run (#2372): the schedule, or a manual dispatch on main. The office dispatches PR branches only.
FULL = ("(github.event_name == 'schedule' || "
        "github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main')")


def test_only_a_full_run_runs_the_tests():
    shard = f"{FULL} && (vars.CI_SHARDS || '[\"1/2\", \"2/2\"]') || '[\"smoke\"]'"
    assert f"shard: ${{{{ fromJSON({shard}) }}}}" in CI
    assert "- name: Tests (a failed test is re-run once)\n        if: matrix.shard != 'smoke'" in CI
    assert "python -m pytest -q --collect-only" in CI
    assert "- name: Smoke check (compile and import)\n        if: matrix.shard == 'smoke'" in CI
    for guard in ("security_invariants", "port_bind", "redact", "remote_routes"):
        assert f"tests/test_{guard}.py" in CI  # the security tests still block a merge


def test_only_a_full_run_tests_every_python():
    expr = f"{FULL} && '[\"3.10\", \"3.11\", \"3.12\"]' || vars.CI_PR_PYTHON || '[\"3.12\"]'"
    assert f"python: ${{{{ fromJSON({expr}) }}}}" in CI


def test_main_runs_the_full_suite_every_12_hours_and_not_on_a_push():
    # #2372: a merge to main starts no CI run. PRs, the office's dispatch and the schedule stay.
    on = CI.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    assert "push:" not in on
    assert "  pull_request:\n" in on and "  workflow_dispatch:\n" in on
    assert '    - cron: "30 1,13 * * *"' in on  # 12 h apart, clear of the 2am Melbourne backup
    assert "12:30am and 12:30pm Melbourne" in on


def test_a_newer_run_of_a_branch_cancels_the_older_one_and_scheduled_and_manual_runs_never_cancel_each_other():
    # The PR run and the office's dispatch of a same-repo branch share a group; a fork's branch gets its own. The
    # scheduled runs sit in "nightly" and a manual run on main in "<repo>-main", so neither cancels the other.
    branch = ("format('{0}-{1}', github.event.pull_request.head.repo.full_name || github.repository, "
              "github.head_ref || github.ref_name)")
    nightly = "github.event_name == 'schedule' && 'nightly'"
    assert f"group: ci-${{{{ {nightly} || {branch} }}}}" in CI
    assert "cancel-in-progress: true" in CI


def test_office_ci_never_starts_a_second_run_for_the_same_commit():
    assert "actions/workflows/ci.yml/runs?head_sha=$head" in OFFICE_CI
    assert "event=workflow_dispatch&head_sha" not in OFFICE_CI  # a pull_request run of the commit counts too
    assert COVERED % "head" in OFFICE_CI
    # A failed runs read is not "no run": the PR is skipped this tick instead of getting a copy.
    assert "trying again next tick.\"\n              continue" in OFFICE_CI


def test_start_ci_counts_coverage_the_same_way_as_office_ci():
    assert "actions/workflows/ci.yml/runs?head_sha=$SHA" in START_CI
    assert COVERED % "SHA" in START_CI
    assert "leaving it to office-ci.yml.\"\n            return 0" in START_CI  # a failed read starts no copy


def test_every_check_that_protects_main_is_still_there():
    for step in ("ruff check .", "Changelog fragments (#941)", "File size guard (#1722)",
                 "Tests (a failed test is re-run once)"):
        assert step in CI, step

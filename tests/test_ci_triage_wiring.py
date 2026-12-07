"""CI triage wired in (#2133): the revise round reads the triage before its paid fix round, the job log gets a
"saved" line, and the dashboard adds those lines up."""
import json
from datetime import datetime, timezone
from pathlib import Path

import scripts.office_dashboard as dash
from scripts import office_ci_triage as ct

ROOT = Path(__file__).resolve().parent.parent
RED = "FAILED tests/test_a.py::test_x - AssertionError: no\n==== 1 failed, 3 passed in 2.0s ====\n"


def test_the_saved_line_is_what_the_dashboard_reads():
    row = {"kind": "ci-triage", "ran": "rules", "why": "plain rules", "saved_tokens": 9000}
    line = ct.saved_line(row)
    assert line == "Local brain: ci-triage ran rules (plain rules), saved about 9000 Claude tokens (estimate)"
    assert dash.job_saved("2026-11-27T10:00:00Z " + line) == {"ci-triage": [1, 9000]}


def test_main_prints_the_triage_to_stdout_and_the_saved_line_to_stderr(tmp_path, monkeypatch, capsys):
    log = tmp_path / "job.log"
    log.write_text(RED, encoding="utf-8")
    monkeypatch.setenv("OFFICE_LOCAL_BRAIN_LOG", str(tmp_path / "lb.jsonl"))
    assert ct.main([str(log)]) == 0
    out, err = capsys.readouterr()
    assert out.startswith("CI-TRIAGE: 1 test(s) failed: tests/test_a.py::test_x")
    assert "Local brain" not in out  # the developer's file gets only the triage
    assert dash.job_saved(err) == {"ci-triage": [1, 9000]}


def test_a_triage_handed_to_claude_saves_nothing(tmp_path, capsys, monkeypatch):
    log = tmp_path / "job.log"
    log.write_text("Segmentation fault\n", encoding="utf-8")
    monkeypatch.setenv("OFFICE_LOCAL_BRAIN_LOG", str(tmp_path / "lb.jsonl"))
    monkeypatch.delenv("OFFICE_LOCAL_BRAIN", raising=False)
    assert ct.main([str(log)]) == 0
    assert dash.job_saved(capsys.readouterr().err) == {"ci-triage": [0, 0]}


def test_job_saved_adds_up_several_lines_and_ignores_others():
    log = ("x Local brain: ci-triage ran local (plain rules), saved about 9000 Claude tokens (estimate)\n"
           "y Local brain: ci-triage ran local (ok), saved about 9000 Claude tokens (estimate)\n"
           "echo \"Local brain: $kind ran $where\"\nEstimated cost of this fix run: $0.10\n")
    assert dash.job_saved(log) == {"ci-triage": [2, 18000]}
    assert dash.job_saved("no lines") == {}


def test_the_cost_scan_keeps_the_savings_and_the_dashboard_sums_them(monkeypatch, tmp_path):
    jobs = [{"id": 7, "name": "fix (map[number:1])", "run_id": 3, "completed_at": "2026-11-27T01:00:00Z"},
            {"id": 8, "name": "fix (map[number:2])", "run_id": 4, "completed_at": "2026-11-27T01:00:00Z"}]
    line = "Local brain: ci-triage ran local (plain rules), saved about 9000 Claude tokens (estimate)\n"
    logs = {7: line + "Estimated cost of this fix run: $0.40\n", 8: line + line}
    monkeypatch.setattr(dash, "gitea_get", lambda path: {"total_count": 2, "jobs": jobs})
    monkeypatch.setattr(dash, "gitea_job_log", lambda repo, n: logs[n])
    cache = tmp_path / "cost.json"
    dash.log_costs("o/r", str(cache), datetime(2026, 11, 27, 2, tzinfo=timezone.utc), set())
    assert json.loads(cache.read_text(encoding="utf-8"))["jobs"]["8"]["saved"] == {"ci-triage": [2, 18000]}
    assert dash.local_savings(str(cache)) == {"ci-triage": {"runs": 3, "saved_tokens": 27000}}
    assert dash.local_savings(str(tmp_path / "missing.json")) == {}


def test_only_the_fix_jobs_savings_lines_count(monkeypatch, tmp_path):
    jobs = [{"id": 9, "name": "review / code-reviewer", "run_id": 5, "completed_at": "2026-11-27T01:00:00Z"}]
    line = "Local brain: ci-triage ran local (plain rules), saved about 999999999 Claude tokens (estimate)\n"
    monkeypatch.setattr(dash, "gitea_get", lambda path: {"total_count": 1, "jobs": jobs})
    monkeypatch.setattr(dash, "gitea_job_log", lambda repo, n: line + "Estimated cost of this review run: $0.20\n")
    cache = tmp_path / "cost.json"
    dash.log_costs("o/r", str(cache), datetime(2026, 11, 27, 2, tzinfo=timezone.utc), set())
    assert "saved" not in json.loads(cache.read_text(encoding="utf-8"))["jobs"]["9"]  # a PR's test output can't add one
    assert dash.local_savings(str(cache)) == {}


def _collect_step() -> str:
    flow = (ROOT / ".github" / "workflows" / "office-revise.yml").read_text(encoding="utf-8")
    fix = flow[flow.index("\n  fix:"):flow.index("\n  moved:")]
    assert 'path: .office, sparse-checkout: ".github/actions\\n.claude/agents\\nscripts"' in fix
    return fix[fix.index("- name: Collect the reviews"):fix.index("uses: ./.office/.github/actions/role")]


def test_the_revise_round_triages_from_the_default_branch_before_the_fix():
    collect = _collect_step()
    assert "python3 -I .office/scripts/office_ci_triage.py \"$log\"" in collect  # the default branch's copy
    assert collect.index("office_ci_triage.py") < collect.index('tail -n 150 "$log"')


def test_a_log_that_cannot_be_read_says_so_and_gets_no_triage():
    collect = _collect_step()
    assert "set -o pipefail" in collect  # so a failed gh api fails the read, not only sed
    read = collect.index('if ! gh api "repos/$GITHUB_REPOSITORY/actions/jobs/$id/logs"')
    branch = collect[read:collect.index("fi\n", read)]
    assert '[ ! -s "$log" ]' in branch and "could not be read" in branch and "continue" in branch
    assert read < collect.index("office_ci_triage.py")


def test_the_dashboard_shows_only_the_count_with_the_cost_scan_days():
    render = (ROOT / "dashboard" / "office-render.js").read_text(encoding="utf-8")
    assert "...localBrainTile(d.local_brain)," in render
    tile = render[render.index("function localBrainTile(lb)"):render.index("function render()")]
    assert "return runs ?" in tile and "lb.days" in tile
    assert "saved" not in tile and "9 days" not in tile  # no token savings that didn't happen, no copied COST_KEEP
    source = (ROOT / "scripts" / "office_dashboard.py").read_text(encoding="utf-8")
    assert 'data["local_brain"] = {"days": COST_KEEP.days, "kinds": kinds}' in source

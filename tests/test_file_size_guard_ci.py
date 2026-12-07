"""File size guard in CI (#1722): its own named step in the "test" job, and a red "test (…)" check blocks the merge."""

import importlib.util
import pathlib
import sys
import types

ROOT = pathlib.Path(__file__).parents[1]
STEP = "- name: File size guard (#1722)"

sys.modules.setdefault("import_bundles", types.SimpleNamespace(AUTH="", call=None))  # no token file, no Gitea
_argv, sys.argv = sys.argv, ["auto_merge2.py"]  # the helper reads its plan files from argv at import
spec = importlib.util.spec_from_file_location("auto_merge2", ROOT / "scripts" / "office-pc" / "auto_merge2.py")
am = importlib.util.module_from_spec(spec)
spec.loader.exec_module(am)
sys.argv = _argv


def job_lines(name: str = "test") -> list[str]:
    """The lines of one job in ci.yml, from its "  name:" line to the next job."""
    lines = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8").splitlines()
    start = lines.index(f"  {name}:")
    end = next((i for i in range(start + 1, len(lines))
                if lines[i].startswith("  ") and not lines[i].startswith("   ") and lines[i].strip()
                and not lines[i].lstrip().startswith("#")), len(lines))
    return [line.strip() for line in lines[start:end]]


def test_the_size_guard_is_its_own_step_in_the_test_job_before_the_full_run():
    steps = job_lines()
    assert STEP in steps, "the size guard must stay inside the test job, which the merge helper reads"
    i = steps.index(STEP)
    assert steps[i + 1] == "run: python -m pytest -q tests/test_file_size_limit.py"
    full = next(n for n, s in enumerate(steps) if s.startswith("- name: Tests"))
    assert i < full, "the size guard runs before the full test run, so it shows red by name first"


def test_a_red_test_check_blocks_the_merge(monkeypatch):
    statuses = {"CI / test (ubuntu-latest, 3.12) (pull_request)": "failure", "Approval gate": "success"}
    monkeypatch.setattr(am, "call", lambda method, path, body=None: {
        "statuses": [{"context": c, "status": s} for c, s in statuses.items()]})
    monkeypatch.setattr(am, "log", lambda m: None)
    assert am.ci("abc") is False
    statuses["CI / test (ubuntu-latest, 3.12) (pull_request)"] = "success"
    assert am.ci("abc") is True

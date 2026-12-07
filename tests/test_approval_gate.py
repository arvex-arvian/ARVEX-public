import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

GATE = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "approval-gate.yml"


def approve_pattern() -> str:
    match = re.search(r"grep -qxE '(VERDICT: APPROVE[^']*)'", GATE.read_text(encoding="utf-8"))
    assert match, "the approval gate's APPROVE pattern is missing"
    return match.group(1)


@pytest.mark.skipif(shutil.which("grep") is None or sys.platform == "win32",
                    reason="the gate runs GNU grep on Linux; Windows grep handles the em dash differently")
@pytest.mark.parametrize(("line", "approved"), [
    ("VERDICT: APPROVE", True),
    ("VERDICT: APPROVE.", True),
    ("VERDICT: APPROVE. Small, well-scoped change.", True),
    ("VERDICT: APPROVE — checks pass", True),
    ("VERDICT: APPROVE with one nit", True),
    ("VERDICT: APPROVED", False),
    ("VERDICT: APPROVE_LATER", False),
    ("VERDICT: APPROVE-WITH-CHANGES", False),
    ("VERDICT: APPROVE/REJECT", False),
    ("VERDICT: APPROVE?", False),
    ("VERDICT: APPROVE or CHANGES REQUESTED", False),
    ("VERDICT: APPROVEé", False),
    ("VERDICT: CHANGES REQUESTED", False),
    ("Verdict: approve", False),
])
def test_gate_reads_the_approvers_verdict(line, approved):
    # The gate also refuses any verdict line that says CHANGES REQUESTED.
    assert "! grep -q 'CHANGES REQUESTED'" in GATE.read_text(encoding="utf-8")
    result = subprocess.run(["grep", "-qxE", approve_pattern()], input=line, text=True, encoding="utf-8")
    assert (result.returncode == 0 and "CHANGES REQUESTED" not in line) is approved

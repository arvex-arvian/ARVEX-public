"""#2200: the merge helper's stuck window is longer than CI's time limit, so a slow but passing test run is never
taken off the plan as stuck."""

import re

from .test_office_pc_merge_line import SCRIPTS, dl

CI = SCRIPTS.parents[1] / ".github" / "workflows" / "ci.yml"


def test_a_pr_is_only_stuck_after_the_longest_test_run_could_end():
    limits = [int(m) for m in re.findall(r"timeout-minutes:\s*(\d+)", CI.read_text(encoding="utf-8"))]
    assert limits and dl.STUCK >= (max(limits) + 15) * 60  # the CI limit plus a quarter hour in the runner queue

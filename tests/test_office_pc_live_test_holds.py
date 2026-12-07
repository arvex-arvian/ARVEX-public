"""No live-test holds since #2279: approved work merges and Dilshan tests it from the test checklist. Holds for his
decision, a step only he can do or a camera stay. Fakes only: nothing talks to Gitea."""

import importlib.util
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).parents[1]
OFFICE = ROOT / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE))


def load(name):
    spec = importlib.util.spec_from_file_location(f"{name}_2279", OFFICE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


idle_guard, queue_empty = load("idle_guard"), load("queue_empty")
HOLD_LABEL = re.compile(r"blocked|waiting-on-dilshan|polish-after-live")
LIVE_TEST = re.compile(r"(?i)live[- ]test|until (he|dilshan) (has )?tested")


def issue(n, *names):
    return {"number": n, "labels": [{"name": x, "id": k} for k, x in enumerate(names)]}


def refill(queue):
    def call(method, path, body=None):
        if path.startswith("/pulls"):
            return []
        return queue if method == "GET" else None
    return idle_guard.refill(call, lambda m: None, {})


def test_a_decision_hold_still_holds():
    # queue_empty's ask and #1989's "waiting-on-dilshan" after two empty fix rounds wait on his answer
    queue = [issue(30, "office-queue", "office-failed", queue_empty.ASK_LABEL),
             issue(31, "office-queue", "office-failed", "blocked"),
             issue(1593, "office-queue", "office-failed"),  # kept: waits on his yes to a milestone
             issue(32, "office-queue", "office-failed")]
    assert refill(queue) == [32]


def test_tickets_held_only_for_his_live_test_are_released():
    queue = [issue(n, "office-queue", "office-failed") for n in (1961, 1965, 2013, 2083)]
    assert sorted(refill(queue)) == [1961, 1965, 2013, 2083]
    assert not {1961, 1965, 2013, 2083} & idle_guard.KEEP


def test_no_script_or_role_file_holds_for_a_live_test():
    files = [*(ROOT / "scripts").rglob("*.py"), *(ROOT / ".claude" / "agents").glob("*.md")]
    found = []
    for path in files:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        for i, line in enumerate(lines):
            near = " ".join(lines[max(0, i - 2):i + 3])
            if HOLD_LABEL.search(line) and LIVE_TEST.search(near):
                found.append(f"{path.relative_to(ROOT)}:{i + 1}")
    assert found == []

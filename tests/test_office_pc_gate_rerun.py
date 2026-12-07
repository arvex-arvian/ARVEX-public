"""Merge helper (#1562, 12 Nov): a red "Approval gate /" job blocks the merge; a cancelled one is run again once."""

import importlib.util
import pathlib
import sys
import types

sys.modules.setdefault("import_bundles", types.SimpleNamespace(AUTH="", call=None))  # no token file, no Gitea
_argv, sys.argv = sys.argv, ["auto_merge2.py"]  # the helper reads its plan files from argv at import
spec = importlib.util.spec_from_file_location(
    "auto_merge2", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "auto_merge2.py")
am = importlib.util.module_from_spec(spec)
spec.loader.exec_module(am)
sys.argv = _argv


class Gitea:
    def __init__(self, gate_runs, statuses, post_error=None):
        self.gate_runs, self.statuses, self.posted, self.post_error = gate_runs, statuses, [], post_error

    def __call__(self, method, path, body=None):
        if method == "POST":
            self.posted.append(path)
            if self.post_error:
                raise self.post_error
            return {}
        if "/status" in path:
            return {"statuses": [{"context": c, "status": s} for c, s in self.statuses.items()]}
        return {"workflow_runs": [{"id": i, "path": "approval-gate.yml@refs/heads/main", "head_sha": "abc",
                                   "status": st, "conclusion": con} for i, st, con in self.gate_runs]}


def ci_with(monkeypatch, gitea):
    monkeypatch.setattr(am, "call", gitea)
    monkeypatch.setattr(am, "log", lambda m: None)
    am.GATE_RERUN.clear()
    return am.ci("abc")


GREEN_TESTS = {"CI / test (ubuntu-latest, 3.12) (pull_request)": "success", "Approval gate": "success"}


def test_a_cancelled_gate_job_is_run_again_once_and_the_merge_waits(monkeypatch):
    g = Gitea([(7, "completed", "cancelled")], {**GREEN_TESTS, "Approval gate / gate (pull_request_target)": "failure"})
    assert ci_with(monkeypatch, g) is None and g.posted == ["/actions/runs/7/rerun"]
    assert am.ci("abc") is False and g.posted == ["/actions/runs/7/rerun"]  # once per commit: then it blocks


def test_a_red_gate_job_blocks_when_the_gate_status_is_not_green(monkeypatch):
    g = Gitea([(7, "completed", "failure")], {**GREEN_TESTS, "Approval gate": "failure",
                                              "Approval gate / gate (pull_request_target)": "failure"})
    assert ci_with(monkeypatch, g) is False and not g.posted


def test_a_failed_gate_run_is_not_run_again_even_with_a_green_gate_status(monkeypatch):
    g = Gitea([(7, "completed", "failure")], {**GREEN_TESTS, "Approval gate / gate (pull_request_target)": "failure"})
    assert ci_with(monkeypatch, g) is False and not g.posted


def test_a_failed_rerun_request_blocks_and_is_tried_again_next_round(monkeypatch):
    g = Gitea([(7, "completed", "cancelled")], {**GREEN_TESTS, "Approval gate / gate (pull_request_target)": "failure"},
              post_error=TimeoutError("timed out"))
    assert ci_with(monkeypatch, g) is False and "abc" not in am.GATE_RERUN
    g.post_error = None
    assert am.ci("abc") is None and g.posted == ["/actions/runs/7/rerun"] * 2


def test_a_newer_gate_run_still_going_makes_the_merge_wait(monkeypatch):
    g = Gitea([(7, "completed", "cancelled"), (9, "running", None)],
              {**GREEN_TESTS, "Approval gate / gate (pull_request_target)": "failure"})
    assert ci_with(monkeypatch, g) is None and not g.posted

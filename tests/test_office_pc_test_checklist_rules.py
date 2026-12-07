"""#2279: the rules around the test checklist: no live-test hold, a decision hold still holds, no ARVEX restart,
and the round's own limits (push timeout, notes budget, paged merged read)."""

import importlib.util
import pathlib
import re
import subprocess
import sys

HERE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


build, reads, tc, qe = load("test_checklist_build"), load("test_checklist_reads"), load("test_checklist"), \
    load("queue_empty")
HOLD = re.compile(r"(?i)(blocked|waiting-on-dilshan|polish-after-live)[^\n]*live[- ]test|live[- ]test[^\n]*"
                  r"(add|label)[^\n]*(blocked|waiting-on-dilshan|polish-after-live)")


def test_no_role_file_or_script_holds_a_pr_for_a_live_test():
    files = [*(ROOT / ".claude" / "agents").glob("*.md"), *(ROOT / "scripts").rglob("*.py"),
             ROOT / "docs" / "owner-rules.md"]
    found = [f.name for f in files if HOLD.search(f.read_text(encoding="utf-8"))]
    assert found == []


def test_the_guard_above_would_catch_a_live_test_hold():
    assert HOLD.search("add the waiting-on-dilshan label until his live test")


def test_a_decision_hold_still_holds():
    """The empty-queue ask waits on Dilshan's choice: still labelled waiting-on-dilshan, and a test checklist round
    never adds or removes a label."""
    posts = []

    def gitea(method, path, body=None):
        if method == "POST":
            posts.append(body)
            return {"number": 900}
        return [{"name": "waiting-on-dilshan", "id": 7}] if path.startswith("/labels") else []

    qe.ask(gitea, print, {"digest": {"found": {"empty": qe.EMPTY}}}, 0)
    assert posts[0]["labels"] == [7]
    src = "".join((HERE / f"{n}.py").read_text(encoding="utf-8") for n in
                  ("test_checklist", "test_checklist_build", "test_checklist_reads", "test_checklist_ticks"))
    assert "/labels/" not in src and '"DELETE"' not in src


def test_nothing_in_the_checklist_restarts_arvex():
    for n in ("test_checklist", "test_checklist_build", "test_checklist_reads", "test_checklist_ticks"):
        src = (HERE / f"{n}.py").read_text(encoding="utf-8").lower()
        assert not re.search(r"restart|shutdown|stop-process|schtasks|arvex\.exe|pythonw?\.exe", src), n


class Proc:
    pid, killed = 4242, False

    def wait(self, timeout):
        raise subprocess.TimeoutExpired("notify.py", timeout)

    def kill(self):
        self.killed = True


def test_a_hung_push_is_killed_and_counts_as_not_sent(monkeypatch):
    proc, logs = Proc(), []
    monkeypatch.setattr(tc.subprocess, "Popen", lambda *a, **k: proc)
    monkeypatch.setattr(tc.subprocess, "run", lambda *a, **k: None)
    monkeypatch.setattr(tc, "log", logs.append)
    assert tc.push("Test checklist", "1 of 2 left") is False and proc.killed
    st = {"open": 50, "total": 2, "left": 1}
    tc.remind(st, 0, 12, tc.push)
    assert "last_push" not in st  # not sent: the next round tries again


def test_out_of_time_the_lines_fall_back_to_the_pr_title():
    calls = []
    feat = reads.notes(lambda *a: calls.append(a), print, build.Feature("f:#7", prs=[10], title="PR title"),
                       budget_ok=lambda: False)
    assert calls == [] and feat.try_ == "PR title" and feat.where == "PC"


def test_an_unreadable_note_leaves_the_rest_of_the_line():
    def gitea(method, path, body=None):
        if path == "/issues/7":
            return {"title": "Ticket 7", "body": "area: **face**"}
        raise OSError("timed out")

    logs = []
    feat = reads.notes(gitea, logs.append, build.Feature("f:#7", prs=[10], title="PR"), lambda: True)
    assert (feat.title, feat.try_, feat.where) == ("Ticket 7", "Ticket 7", "face")
    assert logs == ["test checklist: notes of PR #10 unread (OSError)"]


def test_the_merged_read_stops_at_the_first_page_older_than_the_last_checklist():
    since = build.when("2026-12-01T00:00:00Z")
    new = {"number": 1, "merged": True, "merged_at": "2026-12-01T05:00:00Z", "updated_at": "2026-12-01T05:00:00Z"}
    old = {"number": 2, "merged": True, "merged_at": "2026-11-30T05:00:00Z", "updated_at": "2026-11-30T05:00:00Z"}
    shut = {"number": 3, "merged": False, "merged_at": None, "updated_at": "2026-12-01T06:00:00Z"}
    pages = []

    def gitea(method, path, body=None):
        pages.append(path)
        return [new, shut] + [old] * 48 if "page=1" in path else [old] * 50

    assert [p["number"] for p in reads.merged_since(gitea, since)] == [1] and len(pages) == 2


def test_a_closed_epic_or_milestone_counts_as_a_main_feature():
    since = build.when("2026-12-01T00:00:00Z")
    late = [{"closed_at": "2026-12-01T03:00:00Z"}]
    assert reads.main_done(lambda m, p, b=None: late if "epic" in p else [], since) is True
    assert reads.main_done(lambda m, p, b=None: [{"closed_at": "2026-11-30T03:00:00Z"}], since) is False

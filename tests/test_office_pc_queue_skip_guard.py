"""#2322: an approved PR the merge queue set aside for good loses `ready-to-merge` instead of holding the digest red.

No network, no Gitea: the queue's skips are a dict (or files in tmp_path), Gitea is a fake that records calls, and the
clock is a number.
"""

import importlib.util
import pathlib
import sys
import types

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE))
spec = importlib.util.spec_from_file_location("queue_skip_guard", OFFICE / "queue_skip_guard.py")
qg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qg)

NOW = 1_764_600_000.0
HEAD, NEW = "a" * 40, "b" * 40
LATER = NOW + qg.SET_ASIDE + 1


class Budget(RuntimeError):
    """Stands in for lead_round.RoundBudget: the round's budgeted Gitea call refuses to start."""


class Gitea:
    def __init__(self, refuse=()):
        self.calls, self.refuse = [], set(refuse)

    def __call__(self, method, path, body=None):
        if method in self.refuse:
            raise Budget("round budget")
        self.calls.append((method, path, body))
        return [{"name": "ready-to-merge", "id": 7}, {"name": "merge-conflict", "id": 8}] if method == "GET" else {}

    def posted(self):
        return [c for c in self.calls if c[0] == "POST"]


def pr(n=2302, head=HEAD, *labels, base="main"):
    return {"number": n, "head": {"sha": head}, "base": {"ref": base},
            "labels": [{"name": x} for x in ("ready-to-merge", *labels)]}


def skip(head=HEAD, retry="", why="not carryable: approval is for an older commit"):
    return lambda: {2302: {"head": head, "retry": retry, "why": why}}


def rounds(state, prs, read, *times, gitea=None):
    gitea = gitea or Gitea()
    out = [qg.check(gitea, lambda line: None, state, prs, now=t, read=read) for t in times]
    return gitea, out


def test_a_no_retry_skip_held_over_half_an_hour_loses_the_label_with_one_comment():
    state, prs = {}, [pr()]
    gitea, out = rounds(state, prs, skip(), NOW, LATER)
    assert out == [[], ["2302"]]
    assert gitea.calls[-1] == ("DELETE", "/issues/2302/labels/7", None)
    [(_, path, body)] = gitea.posted()
    assert path == "/issues/2302/comments" and body["body"].startswith("### delivery-lead")
    assert "not carryable: approval is for an older commit" in body["body"] and HEAD[:7] in body["body"]
    assert "ready-to-merge" not in {lb["name"] for lb in prs[0]["labels"]}  # the digest this round sees it gone


def test_no_repeat_comment_or_label_call_in_later_rounds_on_the_same_head():
    state = {}
    gitea, _ = rounds(state, [pr()], skip(), NOW, LATER)
    calls = len(gitea.calls)
    _, out = rounds(state, [pr()], skip(), LATER + 600, LATER + 1200, gitea=gitea)  # a person put the label back
    assert len(gitea.calls) == calls and out == [[], []]


def test_under_half_an_hour_nothing_happens_yet():
    gitea, out = rounds({}, [pr()], skip(), NOW, NOW + qg.SET_ASIDE - 1)
    assert out == [[], []] and gitea.calls == []


@pytest.mark.parametrize("retry", ["ci", "gate"])
def test_a_skip_the_queue_retries_itself_is_left_alone(retry):
    gitea, out = rounds({}, [pr()], skip(retry=retry), NOW, LATER)
    assert out == [[], []] and gitea.calls == []


def test_a_pr_whose_head_moved_is_left_alone_and_its_old_entries_are_forgotten():
    state = {"queue_skip_seen": {"2302": [HEAD, NOW - 3600]}, "queue_skip_told": {"2302": HEAD},
             "queue_skip_dropped": {"2302": HEAD, "9999": HEAD}}
    gitea, out = rounds(state, [pr(head=NEW)], skip(head=HEAD), LATER)
    assert out == [[]] and gitea.calls == []
    assert state["queue_skip_seen"] == state["queue_skip_told"] == state["queue_skip_dropped"] == {}


def test_an_unreadable_queue_file_means_no_skips(tmp_path):
    (tmp_path / "merge_queue.json").write_text("{not json", encoding="utf-8")
    read = lambda: qg.digest_blockers.read_queue_skips(tmp_path)  # noqa: E731
    gitea, out = rounds({}, [pr()], read, NOW, LATER)
    assert out == [[], []] and gitea.calls == []


def test_the_queue_files_are_not_read_when_no_pr_is_approved():
    def read():
        raise AssertionError("read with nothing approved")

    gitea, out = rounds({}, [pr(base="release")], read, NOW)
    assert out == [[]] and gitea.calls == []


def test_a_pr_in_the_merge_helper_is_left_alone():
    gitea, out = rounds({"handed": {"2302": NOW}}, [pr()], skip(), NOW, LATER)
    assert out == [[], []] and gitea.calls == []


def test_the_half_hour_starts_again_once_the_queue_takes_the_pr_back():
    state = {}
    rounds(state, [pr()], skip(), NOW)
    rounds(state, [pr()], lambda: {}, NOW + 60)  # back in the queue
    gitea, out = rounds(state, [pr()], skip(), NOW + 120, LATER)
    assert out == [[], []] and gitea.calls == []


def test_a_round_out_of_budget_after_the_comment_drops_the_label_next_round_without_a_second_comment():
    state = {}
    rounds(state, [pr()], skip(), NOW)
    with pytest.raises(Budget):  # lead_round's guard() logs "queue skip guard skipped: round budget"
        rounds(state, [pr()], skip(), LATER, gitea=Gitea(refuse={"GET", "DELETE"}))
    assert state["queue_skip_told"] == {"2302": HEAD} and state["queue_skip_dropped"] == {}
    gitea, out = rounds(state, [pr()], skip(), LATER + 600)
    assert out == [["2302"]] and gitea.posted() == []
    assert gitea.calls[-1] == ("DELETE", "/issues/2302/labels/7", None)


def test_a_comment_that_fails_is_tried_again_and_the_label_stays_until_then():
    state = {}
    rounds(state, [pr()], skip(), NOW)
    with pytest.raises(Budget):
        rounds(state, [pr()], skip(), LATER, gitea=Gitea(refuse={"POST"}))
    assert state["queue_skip_told"] == {} and state["queue_skip_dropped"] == {}
    gitea, out = rounds(state, [pr()], skip(), LATER + 600)
    assert out == [["2302"]] and len(gitea.posted()) == 1


def test_a_skip_with_no_reason_in_the_log_still_says_so():
    state = {}
    gitea, _ = rounds(state, [pr()], skip(why=""), NOW, LATER)
    assert "no reason left in the queue's log" in gitea.posted()[0][2]["body"]


def test_the_delivery_lead_runs_it_before_the_digest_with_the_budgeted_gitea(monkeypatch):
    order = []
    quiet = types.SimpleNamespace(check=lambda *a, **k: None, run=lambda *a, **k: None)
    for name in ("model_guard", "usage_pacer_step", "runner_guard", "auto_bug_tickets", "promise_guard",
                 "claude_app_guard", "idle_guard", "starve_guard", "ci_retry", "nightly_guard", "red_tickets",
                 "milestone_guard", "clash_week", "clash_days"):
        monkeypatch.setitem(sys.modules, name, quiet)
    monkeypatch.setitem(sys.modules, "queue_skip_guard",
                        types.SimpleNamespace(check=lambda *a: order.append(("queue skip guard", a))))
    monkeypatch.setitem(sys.modules, "digest_guard",
                        types.SimpleNamespace(check=lambda *a, **k: order.append(("digest", a))))
    state, prs, gitea = {}, [pr()], object()
    dl = types.SimpleNamespace(audit_merged=lambda state, gitea: None, call=None, push=None, log=print, git=None,
                               files_of=None, LOG=pathlib.Path("lead.log"))
    spec = importlib.util.spec_from_file_location("lead_guards", OFFICE / "lead_guards.py")
    lg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lg)
    lg.after_merge(dl, state, prs, lambda step: None, lambda name, step: step(), gitea)
    assert [name for name, _ in order] == ["queue skip guard", "digest"]
    assert order[0][1] == (gitea, print, state, prs)

"""Merge line guards (#1562): a conflicted PR can't stall approved ones, and OFFICE_MODEL can't outlive its window."""

import datetime as dt
import importlib.util
import json
import pathlib
import sys
import types
import urllib.error

import pytest

sys.modules.setdefault("import_bundles", types.SimpleNamespace(AUTH="", call=None))  # no token file, no Gitea
SCRIPTS = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dl = load("delivery_lead")
mg = load("model_guard")
NOW = 1_800_000_000.0


def pr(n, labels=("ready-to-merge",), mergeable=True, sha=None):
    return {"number": n, "title": f"PR {n}", "mergeable": mergeable, "base": {"ref": "main"},
            "head": {"sha": sha or f"{n:07d}abc", "ref": f"b{n}"}, "created_at": f"2026-11-12T0{n % 10}:00:00Z",
            "labels": [{"name": x} for x in labels]}


class Gitea:
    def __init__(self):
        self.sent = []
        self.statuses = {}  # head sha -> statuses

    def __call__(self, method, path, body=None):
        self.sent.append((method, path, body))
        if path.startswith("/commits/"):
            return {"statuses": self.statuses.get(path.split("/")[2], [])}
        if path.startswith("/labels"):
            return [{"name": "ready-to-merge", "id": 7}, {"name": "merge-conflict", "id": 8}]
        if "/files" in path:
            return []
        return None

    def writes(self):
        return [(m, p) for m, p, _ in self.sent if m != "GET"]


@pytest.fixture
def office(monkeypatch, tmp_path):
    gitea, pushed = Gitea(), []
    monkeypatch.setattr(dl, "call", gitea)
    monkeypatch.setattr(dl, "HERE", tmp_path)
    monkeypatch.setattr(dl, "push", lambda title, msg: pushed.append(msg))
    monkeypatch.setattr(dl, "log", lambda msg: None)
    gitea.pushed, gitea.dir = pushed, tmp_path
    return gitea


def merge_tree(monkeypatch, rc):
    monkeypatch.setattr(dl, "git", lambda *a, **k: (rc, ""))


# --- Guard 1 ---------------------------------------------------------------------------------------

def test_a_real_conflict_loses_ready_to_merge_and_keeps_merge_conflict(office, monkeypatch):
    merge_tree(monkeypatch, 1)
    prs = [pr(5, ("ready-to-merge", "merge-conflict"), mergeable=False)]
    assert dl.drop_conflicted(prs) == ["5"]
    assert ("DELETE", "/issues/5/labels/7") in office.writes()
    assert ("POST", "/issues/5/labels") not in office.writes()  # merge-conflict was already there
    assert any(p == "/issues/5/comments" for _, p in office.writes())
    assert [lb["name"] for lb in prs[0]["labels"]] == ["merge-conflict"]


def test_a_conflict_without_the_label_gets_merge_conflict_added(office, monkeypatch):
    merge_tree(monkeypatch, 1)
    dl.drop_conflicted([pr(5, mergeable=False)])
    assert ("POST", "/issues/5/labels") in office.writes()


def test_a_conflicted_pr_is_not_handed_over_but_the_next_one_is(office, monkeypatch):
    merge_tree(monkeypatch, 1)
    prs = [pr(5, mergeable=False), pr(6)]
    dl.drop_conflicted(prs)
    state = {"handed": {}, "released": {}}
    note = dl.merge_step({}, [], state, prs, NOW)
    assert note.startswith("handed #6")
    assert (office.dir / "add-6.json").exists() and not (office.dir / "add-5.json").exists()


def test_a_pr_already_in_the_helper_is_left_to_release_stuck(office, monkeypatch):
    merge_tree(monkeypatch, 1)
    assert dl.drop_conflicted([pr(5, mergeable=False)], busy={"5"}) == []
    assert office.writes() == []


def test_a_stale_drop_file_is_removed_when_the_pr_is_handed_over_again(office):
    (office.dir / "drop-5.txt").write_text("stuck", encoding="utf-8")
    state = {"handed": {}, "released": {}}
    assert dl.merge_step({}, [], state, [pr(5)], NOW).startswith("handed #5")
    assert not (office.dir / "drop-5.txt").exists() and (office.dir / "add-5.json").exists()


def test_a_pr_git_can_merge_alone_keeps_ready_to_merge(office, monkeypatch):
    merge_tree(monkeypatch, 0)
    assert dl.drop_conflicted([pr(5, mergeable=False)]) == []
    assert office.writes() == []


def test_a_mergeable_pr_is_still_handed_over(office, monkeypatch):
    merge_tree(monkeypatch, 1)  # must not even be asked
    prs = [pr(5), pr(6, mergeable=None)]
    assert dl.drop_conflicted(prs) == []
    assert dl.merge_step({}, [], {"handed": {}, "released": {}}, prs, NOW).startswith("handed #5")
    handed = json.loads((office.dir / "add-5.json").read_text(encoding="utf-8"))
    assert handed["5"][0] == "PR 5 (#5)"


# --- Guard 2 ---------------------------------------------------------------------------------------

def test_a_pr_in_the_helper_just_under_stuck_stays(office):
    state = {"handed": {"5": NOW - dl.STUCK + 60}, "released": {}}
    plan = {"5": ["PR 5", "0000005", [], ""]}
    note = dl.merge_step(plan, [], state, [pr(5), pr(6)], NOW)
    assert note == "waiting on #5 in the merge helper"
    assert "5" in plan and not (office.dir / "drop-5.txt").exists() and office.pushed == []


def test_a_pr_in_the_helper_over_stuck_leaves_and_the_next_is_handed_over(office):
    state = {"handed": {"5": NOW - dl.STUCK - 60}, "released": {}}
    plan = {"5": ["PR 5", "0000005", [], ""]}
    note = dl.merge_step(plan, [], state, [pr(5), pr(6)], NOW)
    assert note.startswith("handed #6")
    assert plan == {} and (office.dir / "drop-5.txt").exists()
    assert (office.dir / "add-6.json").exists() and not (office.dir / "add-5.json").exists()
    assert ("POST", "/issues/5/comments") in office.writes() and len(office.pushed) == 1


def test_a_released_pr_waits_until_its_branch_moves(office):
    prs = [pr(5), pr(6)]
    state = {"handed": {"5": NOW - dl.STUCK - 60}, "released": {}}
    dl.merge_step({"5": []}, [], state, prs, NOW)
    (office.dir / "add-6.json").unlink()
    assert dl.merge_step({}, [], state, prs, NOW + 60).startswith("handed #6")  # 5 is not handed over again
    (office.dir / "add-6.json").unlink()
    moved = [pr(5, sha="9999999abc")]
    assert dl.merge_step({}, [], state, moved, NOW + 120).startswith("handed #5")


def test_a_released_pr_gets_another_try_after_an_hour_on_the_same_head(office):
    """#1555: approved PRs waited for hours, because a released PR on the same head was never handed over again."""
    prs = [pr(5)]
    state = {"handed": {"5": NOW - dl.STUCK - 60}, "released": {}}
    dl.merge_step({"5": []}, [], state, prs, NOW)
    assert dl.merge_step({}, [], state, prs, NOW + 59 * 60) == "nothing approved to merge"
    assert dl.merge_step({}, [], state, prs, NOW + 61 * 60).startswith("handed #5")
    assert state["released"] == {} and state["released_at"] == {}
    pushes, notes = len(office.pushed), len(comments(office, 5))
    dl.merge_step({"5": []}, [], state, prs, NOW + 62 * 60 + dl.STUCK)  # stuck again on the same head
    assert len(office.pushed) == pushes == 1 and len(comments(office, 5)) == notes == 1  # once per head
    assert dl.merge_step({}, [], state, prs, NOW + 123 * 60 + dl.STUCK).startswith("handed #5")


def test_a_pr_released_before_the_retry_existed_gets_its_hour_too(office):
    """#1555 review: state from before this change has `released` but no `released_at`; it must not wait for good."""
    state = {"handed": {}, "released": {"5": pr(5)["head"]["sha"]}}
    assert dl.merge_step({}, [], state, [pr(5)], NOW) == "nothing approved to merge"
    assert state["released_at"] == {"5": NOW}
    assert dl.merge_step({}, [], state, [pr(5)], NOW + 61 * 60).startswith("handed #5")


def test_a_handover_the_helper_never_picked_up_is_also_released(office):
    (office.dir / "add-5.json").write_text("{}", encoding="utf-8")
    state = {"handed": {"5": NOW - dl.STUCK - 600}, "released": {}}
    note = dl.merge_step({}, [office.dir / "add-5.json"], state, [pr(5), pr(6)], NOW)
    assert note.startswith("handed #6") and not (office.dir / "add-5.json").exists()


def test_a_handover_with_no_recorded_time_starts_its_clock(office):
    state = {"handed": {}, "released": {}}
    dl.merge_step({"5": []}, [], state, [pr(5)], NOW)
    assert state["handed"]["5"] == NOW


# --- a red gate is skipped (#1658) -----------------------------------------------------------------

def red(office, sha, context="Approval gate / gate", status="failure"):
    office.statuses[sha] = [{"context": "Approval gate", "status": "success"}, {"context": context, "status": status}]


def comments(office, n):
    return [b["body"] for m, p, b in office.sent if (m, p) == ("POST", f"/issues/{n}/comments")]


def test_a_pr_with_a_red_gate_is_skipped_with_a_note_and_the_next_is_handed_over(office):
    red(office, pr(5)["head"]["sha"])
    state = {"handed": {}, "released": {}}
    note = dl.merge_step({}, [], state, [pr(5), pr(6)], NOW)
    assert note == "handed #6 to the merge helper (0 more approved waiting); skipped #5 (red gate)"
    assert (office.dir / "add-6.json").exists() and not (office.dir / "add-5.json").exists()
    [body] = comments(office, 5)
    assert body.startswith("### delivery-lead") and "Approval gate / gate is red on 0000005" in body


def test_the_red_gate_note_is_posted_once_per_head(office):
    red(office, pr(5)["head"]["sha"], context="Approval gate", status="error")
    state = {"handed": {}, "released": {}}
    assert dl.merge_step({}, [], state, [pr(5)], NOW) == "nothing approved to merge; skipped #5 (red gate)"
    dl.merge_step({}, [], state, [pr(5)], NOW + 600)
    assert len(comments(office, 5)) == 1
    moved = pr(5, sha="9999999abc")
    red(office, moved["head"]["sha"])
    dl.merge_step({}, [], state, [moved], NOW + 1200)
    assert len(comments(office, 5)) == 2  # a new head that is red again gets its own note


def test_a_gate_that_turns_green_on_the_same_head_is_handed_over(office):
    sha = pr(5)["head"]["sha"]
    red(office, sha)
    state = {"handed": {}, "released": {}}
    dl.merge_step({}, [], state, [pr(5)], NOW)
    office.statuses[sha] = [{"context": "Approval gate / gate", "status": "success"}]
    assert dl.merge_step({}, [], state, [pr(5)], NOW + 600).startswith("handed #5")


def test_other_red_checks_and_a_pending_gate_do_not_skip(office):
    office.statuses[pr(5)["head"]["sha"]] = [{"context": "CI / test", "status": "failure"},
                                             {"context": "Approval gate", "status": "pending"}]
    assert dl.merge_step({}, [], {"handed": {}, "released": {}}, [pr(5)], NOW).startswith("handed #5")


def test_a_gate_status_that_cant_be_read_still_hands_over(office, monkeypatch):
    def broken(method, path, body=None):
        if path.startswith("/commits/"):
            raise OSError("down")
        return office(method, path, body)

    monkeypatch.setattr(dl, "call", broken)
    assert dl.merge_step({}, [], {"handed": {}, "released": {}}, [pr(5)], NOW).startswith("handed #5")


def test_a_failed_gate_note_does_not_stop_the_next_pr_and_is_retried(office, monkeypatch):
    red(office, pr(5)["head"]["sha"])
    down = {"on": True}

    def broken(method, path, body=None):
        if method == "POST" and down["on"]:
            raise OSError("down")
        return office(method, path, body)

    monkeypatch.setattr(dl, "call", broken)
    state = {"handed": {}, "released": {}}
    assert dl.merge_step({}, [], state, [pr(5), pr(6)], NOW).startswith("handed #6")
    assert "5" not in state["gate_red"]
    down["on"] = False
    dl.merge_step({}, [], state, [pr(5)], NOW + 600)
    assert state["gate_red"]["5"] == pr(5)["head"]["sha"] and len(comments(office, 5)) == 1


# --- audit_merged: a red gate job counts (#1562)---------------------------------------------------

def test_audit_flags_a_red_gate_job_even_when_the_gate_status_is_green(office, monkeypatch):
    def call(method, path, body=None):
        if path.startswith("/pulls"):
            return [{"number": 9, "merged_at": "2026-11-12T10:00:00Z", "head": {"sha": "abc"},
                     "labels": [{"name": "ready-to-merge"}]}]
        return {"statuses": [{"context": "Approval gate", "status": "success"},
                             {"context": "Approval gate / gate", "status": "failure"}]}

    monkeypatch.setattr(dl, "call", call)
    dl.audit_merged({"audited_until": "2026-11-12T00:00:00+00:00"})
    assert "Approval gate / gate" in office.pushed[0]


# --- Guard 3 ---------------------------------------------------------------------------------------

def run_model(value, today, state):
    pushed = []
    mg.check(lambda m, p, b=None: {"data": value}, lambda t, msg: pushed.append(msg), lambda m: None, state, today)
    return pushed


def test_opus_passes_inside_its_window_only():
    assert run_model("claude-opus-5-5", dt.date(2026, 11, 7), {}) == []
    assert len(run_model("claude-opus-5-5", dt.date(2026, 11, 12), {})) == 1


def test_sonnet_and_an_unset_value_pass():
    assert run_model("claude-sonnet-5-5", dt.date(2026, 11, 12), {}) == []
    assert run_model("", dt.date(2026, 11, 12), {}) == []


def test_a_wrong_value_alerts_once_not_every_day():
    state = {}
    assert len(run_model("claude-opus-5-5", dt.date(2026, 11, 12), state)) == 1
    assert run_model("claude-opus-5-5", dt.date(2026, 11, 12), state) == []  # same day: not read again
    assert run_model("claude-opus-5-5", dt.date(2026, 11, 13), state) == []  # next day: no repeat
    assert len(run_model("claude-haiku-5-5", dt.date(2026, 11, 14), state)) == 1  # another wrong value


def test_it_alerts_again_after_the_value_was_right_in_between():
    state = {}
    run_model("claude-opus-5-5", dt.date(2026, 11, 12), state)
    run_model("claude-sonnet-5-5", dt.date(2026, 11, 13), state)
    assert len(run_model("claude-opus-5-5", dt.date(2026, 11, 14), state)) == 1


def test_an_unset_variable_answering_404_counts_as_sonnet_and_is_checked_for_the_day():
    state, pushed = {}, []

    def missing(method, path, body=None):
        raise urllib.error.HTTPError("u", 404, "not found", {}, None)

    mg.check(missing, lambda t, m: pushed.append(m), lambda m: None, state, dt.date(2026, 11, 12))
    assert pushed == [] and state["model_checked"] == "2026-11-12"


def test_a_failed_read_is_tried_again_and_nothing_is_changed():
    state, sent = {}, []

    def broken(method, path, body=None):
        sent.append(method)
        raise OSError("down")

    with pytest.raises(OSError):
        mg.check(broken, lambda t, m: None, lambda m: None, state, dt.date(2026, 11, 12))
    assert "model_checked" not in state and sent == ["GET"]

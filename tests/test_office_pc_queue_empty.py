"""#1763: an empty queue is one ask for Dilshan, not a red that comes back. No Gitea, no real files."""

import importlib.util
import json
import pathlib
import sys
from datetime import datetime, timezone

import pytest

HERE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(HERE))


def load(name):
    spec = importlib.util.spec_from_file_location(name, HERE / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


qe = load("queue_empty")
rt = load("red_tickets")
NOW = datetime(2026, 11, 26, 1, 0, tzinfo=timezone.utc).timestamp()
DRY = {"dry": "Nothing queued can start, so the office has no new work."}


def topup(minutes_ago=30, dry=True):
    last = datetime.fromtimestamp(NOW - minutes_ago * 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"last_run": last, "problems": {"queue_dry": {"since": last}} if dry else {}}


def test_a_dry_queue_the_top_up_confirms_becomes_an_ask():
    out = qe.reshape({**DRY, "never": "x"}, NOW, topup())
    assert "dry" not in out and out["empty"] == qe.EMPTY and out["never"] == "x"


@pytest.mark.parametrize("st", [None, {}, topup(dry=False), topup(minutes_ago=180), {"problems": {"queue_dry": {}}},
                                {"last_run": "garbage", "problems": {"queue_dry": {}}},
                                {**topup(), "unreadable_runs": 1}])
def test_without_the_top_ups_word_it_stays_red(st, monkeypatch):
    monkeypatch.setattr(qe, "topup_state", lambda paths=None: st)
    assert qe.reshape(DRY, NOW, st) == DRY and qe.reshape(DRY, NOW) == DRY


def test_the_state_file_is_found_by_env_or_candidates(tmp_path, monkeypatch):
    good = tmp_path / "office_topup.json"
    good.write_text(json.dumps(topup()), encoding="utf-8")
    monkeypatch.setenv("ARVEX_TOPUP_STATE", str(good))
    assert qe.topup_state() == topup()
    monkeypatch.delenv("ARVEX_TOPUP_STATE")
    assert qe.topup_state([tmp_path / "missing.json", good]) == topup()
    assert qe.topup_state([tmp_path / "missing.json"]) is None


class Gitea:
    def __init__(self, open_asks=()):
        self.open_asks, self.posts = list(open_asks), []

    def __call__(self, method, path, body=None):
        if method == "POST":
            self.posts.append(body)
            return {"number": 900}
        if path.startswith("/labels"):
            return [{"name": "waiting-on-dilshan", "id": 7}]
        return self.open_asks


def test_one_ask_while_empty_and_a_new_one_after_it_filled_again():
    gitea, logs = Gitea(), []
    state = {"digest": {"found": {"empty": qe.EMPTY}}}
    assert qe.ask(gitea, logs.append, state, NOW) == 900
    assert qe.ask(gitea, logs.append, state, NOW + 3600) is None
    assert len(gitea.posts) == 1 and gitea.posts[0]["labels"] == [7] and gitea.posts[0]["title"] == qe.ASK_TITLE
    state["digest"]["found"] = {}
    qe.ask(gitea, logs.append, state, NOW + 7200)
    state["digest"]["found"] = {"empty": qe.EMPTY}
    assert qe.ask(gitea, logs.append, state, NOW + 9000) == 900 and len(gitea.posts) == 2


def test_an_open_ask_is_adopted_not_filed_twice():
    gitea = Gitea([{"number": 55, "title": qe.ASK_TITLE}])
    state = {"digest": {"found": {"empty": qe.EMPTY}}}
    assert qe.ask(gitea, print, state, NOW) is None and state["queue_empty"]["asked"] == 55 and gitea.posts == []


def test_a_dry_red_is_no_longer_tied_to_the_closed_1517():
    """#1763 review: KNOWN sent digest:dry to #1517, closed long ago, so a dry red never got a ticket of its own."""
    assert "digest:dry" not in rt.KNOWN and rt.KNOWN["digest:never"] == 1517


def test_the_ask_never_gets_office_queue():
    gitea = Gitea()
    qe.ask(gitea, print, {"digest": {"found": {"empty": qe.EMPTY}}}, NOW)
    assert gitea.posts[0]["labels"] == [7]  # waiting-on-dilshan only: it is a question, not work to build


def test_an_empty_queue_files_no_red_guard_ticket():
    state = {"digest": {"found": {"empty": qe.EMPTY, "dry": "x"}}}
    red = rt.causes(state, NOW, disk=False)
    assert "digest:empty" not in red and "digest:dry" in red


def test_the_ask_reads_labels_through_red_tickets_all_labels(monkeypatch):
    """#2139: one paged label read, shared with the red tickets."""
    used = []
    monkeypatch.setattr(rt, "all_labels", lambda call: used.append(call) or {"waiting-on-dilshan": 7})
    gitea = Gitea()
    assert qe.ask(gitea, print, {"digest": {"found": {"empty": qe.EMPTY}}}, NOW) == 900
    assert used == [gitea] and gitea.posts[0]["labels"] == [7]


def test_a_missing_label_is_logged_and_the_ask_still_goes():
    class NoLabel(Gitea):
        def __call__(self, method, path, body=None):
            return [] if path.startswith("/labels") else super().__call__(method, path, body)

    gitea, logs = NoLabel(), []
    assert qe.ask(gitea, logs.append, {"digest": {"found": {"empty": qe.EMPTY}}}, NOW) == 900
    assert gitea.posts[0]["labels"] == []
    assert logs[0].startswith("WARNING queue empty: no waiting-on-dilshan label")

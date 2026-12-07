"""#2322: the digest's `approved` line says why each approved PR that waited over an hour hasn't merged.

No network, no Gitea: the merge queue's files are written to tmp_path, the Delivery Lead's state is a dict.
"""

import importlib.util
import json
import pathlib
import time

import pytest

HERE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
spec = importlib.util.spec_from_file_location("digest_guard", HERE / "digest_guard.py")
dg = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dg)
import digest_blockers as db  # noqa: E402 - digest_guard put its folder on sys.path, so this is the copy it uses

NOW = time.mktime((2026, 12, 1, 15, 0, 0, 0, 0, -1))
HEAD = "a" * 40


@pytest.fixture(autouse=True)
def no_real_queue(monkeypatch, tmp_path):
    """The office PC's real queue files must not decide these tests."""
    monkeypatch.setattr(db, "QUEUE_DATA", tmp_path / "no-queue")
    monkeypatch.setattr(dg, "free_gb", lambda drive="C:\\": 100.0)
    monkeypatch.setattr(dg, "DISK_GUARD_STATE", tmp_path / "disk_guard.json")
    monkeypatch.setattr(dg, "read_cut_off", lambda now, db_path=dg.DB: None)
    monkeypatch.setattr(dg, "read_last_audit", lambda call, now: "2026-12-01")


def pr(n, *labels, head=HEAD, base="main", mergeable=True, age=2 * 3600):
    return {"number": n, "labels": [{"name": x} for x in ("ready-to-merge", *labels)], "head": {"sha": head},
            "base": {"ref": base}, "mergeable": mergeable,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(NOW - age))}


def queue_files(folder, skipped, log=""):
    folder.mkdir()
    (folder / "merge_queue.json").write_text(json.dumps({"phase": "idle", "skipped": skipped}), encoding="utf-8")
    (folder / "merge_queue.log").write_text(log, encoding="utf-8")
    return folder


def test_a_pr_the_queue_skipped_at_its_head_with_no_retry_is_named_with_why(tmp_path):
    folder = queue_files(tmp_path / "q", {"2308": {"head": HEAD, "retry": ""}},
                         "2026-12-01T14:00:00Z pr=2308 skipped: Gitea refused the merge (head moved or not "
                         "mergeable); pr=2309 state=waiting_ci ci=running\n")
    line = dg.pr_problems([pr(2308)], NOW, blockers=db.why({}, NOW, lambda: db.read_queue_skips(folder)))["approved"]
    assert "2308: skipped: Gitea refused the merge (head moved or not mergeable)" in line


def test_the_newest_skip_reason_wins_and_a_missing_reason_falls_back_to_the_retry(tmp_path):
    folder = queue_files(tmp_path / "q", {"5": {"head": HEAD, "retry": "ci"}, "6": {"head": HEAD, "retry": "gate"}},
                         "t pr=5 skipped: no ci.yml run on aaaaaaa after 20 min\n"
                         "t pr=5 skipped: ci.yml is red on aaaaaaa\n")
    skips = db.read_queue_skips(folder)
    assert db.blocker(pr(5), {}, skips, NOW) == "skipped: ci.yml is red on aaaaaaa"
    assert db.blocker(pr(6), {}, skips, NOW) == "skipped: Approval gate not green on this commit"


def test_a_skip_at_an_older_head_is_not_a_blocker(tmp_path):
    folder = queue_files(tmp_path / "q", {"5": {"head": "b" * 40, "retry": ""}}, "t pr=5 skipped: not carryable\n")
    assert db.blocker(pr(5), {}, db.read_queue_skips(folder), NOW) == "in queue"


@pytest.mark.parametrize("content", ["", "{not json", "[]", '{"skipped": []}', '{"skipped": {"x": {"head": 1}}}'])
def test_a_missing_or_broken_queue_file_is_no_blocker_and_no_crash(tmp_path, content):
    assert db.read_queue_skips(tmp_path / "absent") == {}
    (tmp_path / "merge_queue.json").write_text(content, encoding="utf-8")
    assert db.read_queue_skips(tmp_path) == {}


def test_each_blocker_the_office_knows_is_named():
    lead = {"gate_red": {"3": HEAD}, "released": {"4": HEAD}, "handed": {"7": NOW - 25 * 60}}
    assert db.blocker(pr(1, "merge-conflict"), lead, {}, NOW) == "conflict with main"
    assert db.blocker(pr(2, mergeable=False), lead, {}, NOW) == "conflict with main"
    assert db.blocker(pr(8, base="release"), lead, {}, NOW) == "not based on main"
    assert db.blocker(pr(3), lead, {}, NOW) == "skipped: Approval gate red on this commit"
    assert db.blocker(pr(4), lead, {}, NOW) == "skipped: stuck in the merge helper, another try within the hour"
    assert db.blocker(pr(7), lead, {}, NOW) == "in the merge helper for 25 min"
    assert db.blocker(pr(9), lead, {}, NOW) == "in queue"
    # a gate or a release on an older head says nothing about the new one
    assert db.blocker(pr(3, head="c" * 40), lead, {}, NOW) == "in queue"


def test_an_odd_lead_state_or_a_failed_read_still_leaves_the_red_with_the_pr_named():
    def broken():
        raise RuntimeError("boom")

    odd = db.why({"handed": ["not", "a", "dict"]}, NOW)
    assert "1: blocker not readable" in dg.pr_problems([pr(1)], NOW, blockers=odd)["approved"]
    assert "2: blocker not readable" in dg.pr_problems([pr(2)], NOW, blockers=db.why({}, NOW, broken))["approved"]


def test_the_queue_files_are_read_once_and_only_when_a_pr_waited_over_an_hour():
    reads = []

    def read():
        reads.append(1)
        return {}

    blockers = db.why({}, NOW, read)
    assert dg.pr_problems([pr(1, age=600)], NOW, blockers=blockers) == {}
    assert reads == []
    dg.pr_problems([pr(1), pr(2)], NOW, blockers=blockers)
    assert reads == [1]


def test_check_puts_the_blockers_on_the_approved_line_from_the_lead_state():
    state = {"gate_red": {"2302": HEAD}, "handed": {"2309": NOW - 5 * 60}}
    dg.check(lambda *a, **k: [], lambda *a: None, lambda msg: None, state, [pr(2302), pr(2308), pr(2309)], now=NOW)
    line = state["digest"]["found"]["approved"]
    assert line == ("3 approved PR(s) have waited over an hour to merge (2302: skipped: Approval gate red on this "
                    "commit; 2308: in queue; 2309: in the merge helper for 5 min).")

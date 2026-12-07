"""Delivery Lead merge audit (#1495): merge times are compared as times, whatever timezone they are written in."""

import importlib.util
import pathlib
import sys
import types

sys.modules.setdefault("import_bundles", types.SimpleNamespace(AUTH="", call=None))  # no token file, no Gitea
spec = importlib.util.spec_from_file_location(
    "delivery_lead", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "delivery_lead.py")
dl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dl)


def run_audit(monkeypatch, state, pulls):
    pushed = []

    def call(method, path, body=None):
        if path.startswith("/pulls"):
            return pulls
        return {"statuses": [{"context": "test", "status": "failure"}]}

    monkeypatch.setattr(dl, "call", call)
    monkeypatch.setattr(dl, "push", lambda title, msg: pushed.append(msg))
    monkeypatch.setattr(dl, "log", lambda msg: None)
    dl.audit_merged(state)
    return pushed


def red_pr(number, merged_at):
    return {"number": number, "merged_at": merged_at, "head": {"sha": "abc"}, "labels": [{"name": "ready-to-merge"}]}


def test_a_merge_in_another_timezone_after_the_last_audit_is_flagged(monkeypatch):
    # 10:30 UTC is after 20:00+11:00 (09:00 UTC); as strings "2026-11-10T10:30" < "2026-11-10T20:00"
    state = {"audited_until": "2026-11-10T20:00:00+11:00"}
    pushed = run_audit(monkeypatch, state, [red_pr(5, "2026-11-10T10:30:00Z")])
    assert len(pushed) == 1 and "red: test" in pushed[0]
    assert dl.when(state["audited_until"]) == dl.when("2026-11-10T10:30:00+00:00")


def test_a_merge_before_the_last_audit_is_not_flagged_again(monkeypatch):
    # 21:00+11:00 (10:00 UTC) is before 11:00 UTC, though "2026-11-10T21:00" > "2026-11-10T11:00" as strings
    state = {"audited_until": "2026-11-10T11:00:00+00:00"}
    assert run_audit(monkeypatch, state, [red_pr(6, "2026-11-10T21:00:00+11:00")]) == []
    assert state["audited_until"] == "2026-11-10T11:00:00+00:00"


def test_the_first_run_starts_from_now(monkeypatch):
    state = {}
    assert run_audit(monkeypatch, state, [red_pr(7, "2020-01-01T00:00:00Z")]) == []
    assert dl.when(state["audited_until"]).tzinfo is not None


def test_a_finished_audit_records_when_it_ran(monkeypatch):
    # #2353: the stall alerts trust `audited_until` only while this is recent
    state = {"audited_until": "2026-11-10T11:00:00+00:00"}
    before = dl.dt.datetime.now(dl.dt.timezone.utc).timestamp()
    run_audit(monkeypatch, state, [])
    assert before <= state["audited_at"] <= dl.dt.datetime.now(dl.dt.timezone.utc).timestamp()


def test_a_trailing_z_reads_as_utc():
    # Gitea writes "Z"; Python 3.10's fromisoformat rejects it, which made every audit run "skipped" there
    utc = dl.dt.timezone.utc
    assert dl.when("2026-11-10T10:30:00Z") == dl.dt.datetime(2026, 11, 10, 10, 30, tzinfo=utc)

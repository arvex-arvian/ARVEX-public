"""Speed guard (#1571, #1570): its health page row and its place in the Delivery Lead round. No Gitea, no push.

Moved out of test_office_pc_speed_guard.py so each file stays under 200 lines (Dilshan's split rule, 18 Nov).
"""

import json
import sys
import types

import pytest

from tests.test_office_pc_speed_guard import NOW, load_module, sg

gs = load_module("guard_status")


def test_speed_row_from_state():
    row = gs.speed_row({"hq": 8.0, "gitea": 0.3, "round": 591, "slow": True})
    assert row["name"] == "Speed" and row["state"] == "alert"
    assert "HQ 8 s" in row["detail"] and "Gitea 0.3 s" in row["detail"] and "591 s" in row["detail"]
    assert "SLOW" in row["detail"]
    ok = gs.speed_row({"hq": 1.0, "gitea": 0.3, "round": None, "slow": False})
    assert ok["state"] == "ok" and "OK" in ok["detail"] and "no data" in ok["detail"]


def test_speed_row_shows_the_wal_next_to_the_times():
    row = gs.speed_row({"hq": 1.0, "gitea": 0.3, "round": 40, "wal_mb": 445.2, "slow": True})
    assert "HQ 1 s, Gitea 0.3 s, WAL 445.2 MB" in row["detail"] and row["state"] == "alert"
    assert "300 MB" in row["detail"]


@pytest.mark.parametrize("old", [{}, {"wal_mb": None}, {"wal_mb": "x"}, {"wal_mb": True}])
def test_speed_row_without_a_wal_says_no_data(old):
    row = gs.speed_row({"hq": 1.0, "gitea": 0.3, "round": 40, "slow": False, **old})
    assert "WAL: no data" in row["detail"] and row["state"] == "ok"


@pytest.mark.parametrize("bad", [None, {}, {"hq": "x", "gitea": 1, "slow": False}, {"hq": 1}])
def test_speed_row_without_data_is_not_an_error(bad):
    row = gs.speed_row(bad)
    assert row["state"] == "ok" and "No data yet" in row["detail"]


def test_speed_row_in_rows_and_skipped_word():
    names = {r["name"]: r for r in gs.rows({}, [], NOW)}
    assert "No data yet" in names["Speed"]["detail"]
    skipped = {r["name"]: r for r in gs.rows({}, ["12 Nov 10:00 speed guard skipped: HTTPError"], NOW)}
    assert skipped["Speed"]["state"] == "skipped"


def test_write_reads_the_speed_state(tmp_path):
    speed = tmp_path / "speed.json"
    speed.write_text(json.dumps({"hq": 8.0, "gitea": 0.3, "round": 591, "slow": True}), encoding="utf-8")
    log = tmp_path / "log.txt"
    log.write_text("", encoding="utf-8")
    gs.write({}, log, 0, out_dir=tmp_path, now=NOW, docker_state=tmp_path / "none.json",
              disk_state=tmp_path / "none2.json", free=50.0, speed_state=speed,
              find_disabled=lambda: None)
    row = next(r for r in json.loads((tmp_path / "guards.json").read_text(encoding="utf-8"))["rows"]
               if r["name"] == "Speed")
    assert row["state"] == "alert"
    gs.write({}, log, 0, out_dir=tmp_path, now=NOW, docker_state=tmp_path / "none.json",
             disk_state=tmp_path / "none2.json", free=50.0, speed_state=tmp_path / "missing.json",
             find_disabled=lambda: None)
    row = next(r for r in json.loads((tmp_path / "guards.json").read_text(encoding="utf-8"))["rows"]
               if r["name"] == "Speed")
    assert row["state"] == "ok" and "No data yet" in row["detail"]


def load_delivery_lead():
    sys.modules.setdefault("import_bundles", types.SimpleNamespace(AUTH="", call=None))  # no token file, no Gitea
    return load_module("delivery_lead")


def test_main_goes_on_when_the_speed_guard_raises(tmp_path, monkeypatch):
    dl = load_delivery_lead()
    logs = []
    monkeypatch.setattr(dl, "HERE", tmp_path)
    monkeypatch.setattr(dl, "STATE", tmp_path / "delivery_lead_state.json")
    monkeypatch.setattr(dl, "LOG", tmp_path / "log.txt")
    monkeypatch.setattr(dl, "log", logs.append)
    monkeypatch.setattr(dl, "open_prs", lambda: [])
    monkeypatch.setattr(dl, "ensure_clone", lambda: None)
    monkeypatch.setattr(dl, "audit_merged", lambda state, gitea=None: None)
    monkeypatch.setattr(dl, "DISK_GUARD", tmp_path / "none.py")

    def boom(*args, **kwargs):
        raise RuntimeError("guard broke")

    # main() runs every real guard. Unstubbed, this test did real work when run on the office PC (#1572): it wrote
    # the live heartbeat and health page with made-up rows, checked the real Claude app and real Docker (which can
    # stop the runners), and could send a push. So every guard the round calls is a no-op here.
    called = []
    quiet = types.SimpleNamespace(check=lambda *a, **k: called.append("check"), run=lambda *a, **k: None,
                                  beat=lambda *a, **k: called.append("beat"),
                                  write=lambda *a, **k: called.append("write"))
    for name in ("heartbeat", "docker_guard", "burn_guard", "model_guard", "runner_guard", "auto_bug_tickets",
                 "promise_guard", "claude_app_guard", "idle_guard", "starve_guard", "ci_retry", "digest_guard",
                 "red_tickets", "guard_status", "disk_watch", "wal_guard",
                 "clash_week", "usage_pacer_step"):
        monkeypatch.setitem(sys.modules, name, quiet)
    monkeypatch.setattr(dl, "push", lambda title, msg: called.append("push"))
    monkeypatch.setitem(sys.modules, "speed_guard", types.SimpleNamespace(check=boom))
    dl.main()
    assert "push" not in called and "beat" in called and "write" in called  # the stubs ran, nothing real did
    assert "speed guard skipped: RuntimeError" in logs
    assert any("round took" in line for line in logs)  # the round ran to its end
    assert "round_seconds" in json.loads((tmp_path / "delivery_lead_state.json").read_text(encoding="utf-8"))


def test_a_round_stopped_by_the_timer_records_its_length(tmp_path, monkeypatch):
    dl = load_delivery_lead()
    exits = []
    state_file = tmp_path / "delivery_lead_state.json"
    monkeypatch.setattr(dl, "STATE", state_file)
    monkeypatch.setattr(dl, "log", lambda msg: None)
    monkeypatch.setattr(dl.os, "_exit", exits.append)
    state_file.write_text(json.dumps({"round_seconds": 40, "handed": {}}), encoding="utf-8")
    dl.stop_round()
    state = json.loads(state_file.read_text(encoding="utf-8"))
    assert state["round_seconds"] == dl.ROUND_LIMIT and state["handed"] == {} and exits == [3]
    assert sg.message(1, 1, state["round_seconds"])  # 15 minutes is a slow round to the guard

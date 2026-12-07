"""Office state files (#1572, #1647): a cut-off write, a full disk or a broken file can't stop the next round."""

import errno
import importlib.util
import json
import pathlib
import sys
import types

spec = importlib.util.spec_from_file_location(
    "state_file", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "state_file.py")
sf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sf)


def test_what_is_saved_is_loaded_and_no_temp_file_is_left(tmp_path):
    path = tmp_path / "delivery_lead_state.json"
    sf.save(path, {"handed": {"7": 1.5}})
    assert sf.load(path, lambda m: None) == {"handed": {"7": 1.5}}
    assert not [p for p in tmp_path.iterdir() if p.name.endswith(".tmp")]


def test_a_missing_file_is_an_empty_state_and_says_nothing(tmp_path):
    logged = []
    assert sf.load(tmp_path / "none.json", logged.append) == {} and logged == []


def test_a_truncated_file_is_an_empty_state_with_one_log_line(tmp_path):
    path = tmp_path / "delivery_lead_state.json"
    path.write_text('{"handed": {"7": 1.', encoding="utf-8")  # a round killed mid-write, before #1572
    logged = []
    assert sf.load(path, logged.append) == {}
    assert len(logged) == 1 and "unreadable" in logged[0]


def test_a_file_that_is_not_an_object_is_an_empty_state(tmp_path):
    path = tmp_path / "delivery_lead_state.json"
    path.write_text("[1, 2]", encoding="utf-8")
    assert sf.load(path, lambda m: None) == {}


def test_a_failed_save_keeps_the_last_good_file(tmp_path):
    path = tmp_path / "delivery_lead_state.json"
    sf.save(path, {"ok": 1})
    try:
        sf.save(path, {"bad": {1, 2}})  # a set can't be written as JSON
    except TypeError:
        pass
    assert sf.load(path, lambda m: None) == {"ok": 1}


def broken(tmp_path, text=""):
    """A state file a full disk left behind (14 Nov, 1:45am: 0 bytes), next to the last good `.bak`."""
    path = tmp_path / "delivery_lead_state.json"
    sf.save(path, {"handed": {"7": 1.5}})
    path.write_text(text, encoding="utf-8")
    return path


def test_a_save_also_keeps_a_backup_and_no_temp_files(tmp_path):
    path = tmp_path / "delivery_lead_state.json"
    assert sf.save(path, {"handed": {"7": 1.5}}, lambda m: None) is True
    assert json.loads((tmp_path / "delivery_lead_state.json.bak").read_text(encoding="utf-8")) == {"handed": {"7": 1.5}}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["delivery_lead_state.json", "delivery_lead_state.json.bak"]


def test_an_empty_file_falls_back_to_the_backup_and_is_kept_aside(tmp_path):
    path = broken(tmp_path)
    logged = []
    assert sf.load(path, logged.append) == {"handed": {"7": 1.5}}
    assert len(logged) == 1 and "unreadable" in logged[0] and ".bak" in logged[0]
    aside = [p for p in tmp_path.iterdir() if ".corrupt-" in p.name]
    assert len(aside) == 1 and aside[0].read_text(encoding="utf-8") == "" and not path.exists()


def test_an_empty_file_with_no_backup_is_an_empty_state(tmp_path):
    path = tmp_path / "delivery_lead_state.json"
    path.write_text("", encoding="utf-8")
    logged = []
    assert sf.load(path, logged.append) == {}
    assert len(logged) == 1 and "empty state" in logged[0]


def test_a_broken_backup_too_is_an_empty_state(tmp_path):
    path = broken(tmp_path, '{"handed": ')
    (tmp_path / "delivery_lead_state.json.bak").write_text("[]", encoding="utf-8")
    assert sf.load(path, lambda m: None) == {}


def test_a_broken_file_pushes_once_across_two_loads(tmp_path):
    path = broken(tmp_path)
    pushed = []
    assert sf.load(path, lambda m: None, lambda title, msg: pushed.append((title, msg))) == {"handed": {"7": 1.5}}
    assert sf.load(path, lambda m: None, lambda title, msg: pushed.append((title, msg))) == {"handed": {"7": 1.5}}
    assert len(pushed) == 1 and "delivery_lead_state.json" in pushed[0][1]


def test_the_backup_still_carries_the_state_when_the_round_after_a_recovery_cannot_save(tmp_path):
    # QA on #1649: the broken file is gone after the first load; a missing file must still read the `.bak`
    path = broken(tmp_path)
    sf.load(path, lambda m: None)
    logged = []
    assert sf.load(path, logged.append) == {"handed": {"7": 1.5}}
    assert len(logged) == 1 and "missing" in logged[0] and ".bak" in logged[0]


def test_a_read_only_load_never_moves_the_file_or_pushes(tmp_path):
    # live_plan.json belongs to auto_merge2.py: moving it aside would push every round while that writer re-breaks it
    path = tmp_path / "live_plan.json"
    path.write_text("", encoding="utf-8")
    logged, pushed = [], []
    assert sf.load(path, logged.append, lambda t, m: pushed.append(t), read_only=True) == {}
    assert len(logged) == 1 and "unreadable" in logged[0] and pushed == []
    assert sorted(p.name for p in tmp_path.iterdir()) == ["live_plan.json"]


def test_temp_files_are_per_writer(tmp_path, monkeypatch):
    # code-reviewer on #1649: the timer thread and the round's own save must not share one `.tmp`
    names = []
    real_open = open

    def spy(f, *args, **kwargs):
        names.append(pathlib.Path(f).name)
        return real_open(f, *args, **kwargs)

    monkeypatch.setattr(sf, "open", spy, raising=False)
    sf.save(tmp_path / "delivery_lead_state.json", {"ok": 1})
    assert names and all(str(sf.os.getpid()) in name and name.endswith(".tmp") for name in names)


def test_a_push_that_fails_does_not_stop_the_load(tmp_path):
    path = broken(tmp_path)
    logged = []

    def push(title, msg):
        raise OSError("ntfy down")

    assert sf.load(path, logged.append, push) == {"handed": {"7": 1.5}}
    assert any("push failed" in line for line in logged)


def test_a_file_that_cannot_be_moved_aside_does_not_push_every_round(tmp_path, monkeypatch):
    path = broken(tmp_path)
    pushed = []

    def no_move(src, dst):
        raise PermissionError("in use")

    monkeypatch.setattr(sf.os, "replace", no_move)
    assert sf.load(path, lambda m: None, lambda t, m: pushed.append(t)) == {"handed": {"7": 1.5}}
    assert pushed == []


def test_a_full_disk_keeps_the_old_file_and_backup_and_leaves_no_temp_file(tmp_path, monkeypatch):
    path = tmp_path / "delivery_lead_state.json"
    sf.save(path, {"ok": 1})

    def full(fd):
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(sf.os, "fsync", full)
    logged = []
    assert sf.save(path, {"ok": 2}, logged.append) is False
    assert sf.load(path, lambda m: None) == {"ok": 1}
    assert json.loads((tmp_path / "delivery_lead_state.json.bak").read_text(encoding="utf-8")) == {"ok": 1}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["delivery_lead_state.json", "delivery_lead_state.json.bak"]
    assert len(logged) == 1 and "not saved" in logged[0] and "OSError" in logged[0]


def test_a_failed_backup_write_still_saves_the_state(tmp_path, monkeypatch):
    path = tmp_path / "delivery_lead_state.json"
    sf.save(path, {"ok": 1})
    real = sf._write

    def no_backup(target, text):
        if target.name.endswith(".bak"):
            raise OSError(errno.ENOSPC, "No space left on device")
        real(target, text)

    monkeypatch.setattr(sf, "_write", no_backup)
    logged = []
    assert sf.save(path, {"ok": 2}, logged.append) is True
    assert sf.load(path, lambda m: None) == {"ok": 2}
    assert json.loads((tmp_path / "delivery_lead_state.json.bak").read_text(encoding="utf-8")) == {"ok": 1}
    assert len(logged) == 1 and ".bak not saved" in logged[0]


def delivery_lead(tmp_path, monkeypatch):
    """The Delivery Lead with every guard, Gitea, git and push stubbed: nothing real runs (#1572)."""
    monkeypatch.setitem(sys.modules, "import_bundles", types.SimpleNamespace(AUTH="", call=None))
    spec = importlib.util.spec_from_file_location(
        "delivery_lead", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "delivery_lead.py")
    dl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(dl)
    run = types.SimpleNamespace(logs=[], pushed=[])
    monkeypatch.setattr(dl, "HERE", tmp_path)
    monkeypatch.setattr(dl, "STATE", tmp_path / "delivery_lead_state.json")
    monkeypatch.setattr(dl, "LOG", tmp_path / "log.txt")
    monkeypatch.setattr(dl, "log", run.logs.append)
    monkeypatch.setattr(dl, "push", lambda title, msg: run.pushed.append(title))
    monkeypatch.setattr(dl, "open_prs", lambda: [])
    monkeypatch.setattr(dl, "ensure_clone", lambda: None)
    monkeypatch.setattr(dl, "audit_merged", lambda state, gitea=None: None)
    monkeypatch.setattr(dl, "DISK_GUARD", tmp_path / "none.py")
    monkeypatch.setattr(dl.os, "_exit", lambda code: None)
    quiet = types.SimpleNamespace(check=lambda *a, **k: None, run=lambda *a, **k: None, beat=lambda *a, **k: None,
                                  write=lambda *a, **k: None)
    for name in ("heartbeat", "wal_guard", "docker_guard", "speed_guard", "burn_guard", "model_guard", "runner_guard",
                 "auto_bug_tickets", "promise_guard", "claude_app_guard", "idle_guard", "ci_retry", "digest_guard",
                 "red_tickets", "starve_guard",
                 "guard_status", "disk_watch", "clash_week", "usage_pacer_step"):
        monkeypatch.setitem(sys.modules, name, quiet)
    return dl, run


def test_a_disk_watch_that_raises_does_not_stop_the_round(tmp_path, monkeypatch):
    dl, run = delivery_lead(tmp_path, monkeypatch)

    def boom(*args, **kwargs):
        raise RuntimeError("watch broke")

    monkeypatch.setitem(sys.modules, "disk_watch", types.SimpleNamespace(check=boom))
    dl.main()
    assert "disk watch skipped: RuntimeError" in run.logs
    assert any("round took" in line for line in run.logs) and run.pushed == []


def test_a_round_with_an_empty_state_file_and_plan_runs_to_its_end(tmp_path, monkeypatch):
    dl, run = delivery_lead(tmp_path, monkeypatch)
    (tmp_path / "delivery_lead_state.json").write_text("", encoding="utf-8")  # 14 Nov, 1:45am, full disk
    (tmp_path / "live_plan.json").write_text("", encoding="utf-8")
    dl.main()
    assert any("round took" in line for line in run.logs)  # the round ran to its end
    state = json.loads((tmp_path / "delivery_lead_state.json").read_text(encoding="utf-8"))
    assert "round_seconds" in state and state["handed"] == {}
    assert json.loads((tmp_path / "delivery_lead_state.json.bak").read_text(encoding="utf-8")) == state
    assert len(run.pushed) == 1  # the broken state file; the plan belongs to auto_merge2.py and is only logged
    assert (tmp_path / "live_plan.json").exists()
    dl.main()
    assert len(run.pushed) == 1


def test_a_plan_file_that_its_writer_keeps_breaking_never_pushes_and_stays_put(tmp_path, monkeypatch):
    # code-reviewer on #1649: auto_merge2.py rewrites live_plan.json in place every minute
    dl, run = delivery_lead(tmp_path, monkeypatch)
    plan = tmp_path / "live_plan.json"
    for _ in range(2):
        plan.write_text("", encoding="utf-8")
        dl.main()
    assert sum("round took" in line for line in run.logs) == 2
    assert run.pushed == [] and plan.exists()
    assert not [p for p in tmp_path.iterdir() if ".corrupt-" in p.name]


def test_a_round_stopped_by_the_timer_never_pushes(tmp_path, monkeypatch):
    # code-reviewer on #1649: a push that hangs on the timer thread would keep a stuck round alive
    dl, run = delivery_lead(tmp_path, monkeypatch)
    (tmp_path / "delivery_lead_state.json").write_text("", encoding="utf-8")
    dl.stop_round()
    assert run.pushed == []


def test_a_round_stopped_by_the_timer_on_an_empty_state_file_writes_a_valid_one(tmp_path, monkeypatch):
    dl, run = delivery_lead(tmp_path, monkeypatch)
    (tmp_path / "delivery_lead_state.json").write_text("", encoding="utf-8")
    dl.stop_round()
    state = json.loads((tmp_path / "delivery_lead_state.json").read_text(encoding="utf-8"))
    assert state == {"round_seconds": dl.ROUND_LIMIT}


def test_a_round_stopped_by_the_timer_on_a_full_disk_keeps_the_old_file(tmp_path, monkeypatch):
    dl, run = delivery_lead(tmp_path, monkeypatch)
    path = tmp_path / "delivery_lead_state.json"
    path.write_text(json.dumps({"handed": {"7": 1.5}}), encoding="utf-8")

    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "No space left on device")

    def full_in_place(self, *args, **kwargs):  # an in-place write opens (truncates) the file, then runs out of space
        open(self, "w").close()
        full()

    monkeypatch.setattr(dl.state_file.os, "fsync", full)
    monkeypatch.setattr(pathlib.Path, "write_text", full_in_place)
    dl.stop_round()
    assert json.loads(path.read_text(encoding="utf-8")) == {"handed": {"7": 1.5}}
    assert any("not saved" in line for line in run.logs)

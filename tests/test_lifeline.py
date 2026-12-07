import faulthandler
import logging

import pytest

from arvex import lifeline


@pytest.fixture
def watched(monkeypatch):
    registered = []
    monkeypatch.setattr(lifeline.atexit, "register", registered.append)
    yield registered
    lifeline._exit_file.clear()
    faulthandler.disable()
    for kept in lifeline._kept:
        if hasattr(kept, "close"):
            kept.close()
    lifeline._kept.clear()


def test_start_and_exit_are_logged_and_crashes_go_to_a_file(tmp_path, caplog, watched):
    crash = tmp_path / "logs" / "crash.log"
    with caplog.at_level(logging.INFO, logger="arvex.lifeline"):
        lifeline.watch_exit(crash, tmp_path / "lifeline.json")
        assert "ARVEX started (process" in caplog.text
        watched[0]()
        assert "ARVEX is exiting" in caplog.text
    assert faulthandler.is_enabled()
    assert "started" in crash.read_text(encoding="utf-8")  # each run is marked in the crash log


def test_console_events_are_named():
    assert lifeline.describe_console_event(2) == "its console window was closed"
    assert lifeline.describe_console_event(6) == "Windows is shutting down"
    assert lifeline.describe_console_event(9) == "console event 9"


def test_a_run_is_marked_running_until_it_quits(tmp_path, watched):
    exit_file = tmp_path / "data" / "lifeline.json"
    assert lifeline.last_exit(exit_file) is None  # never started
    lifeline.watch_exit(tmp_path / "crash.log", exit_file)
    assert lifeline.last_exit(exit_file) == lifeline.RUNNING  # running, killed or closed: no crash evidence
    lifeline.mark_exit(lifeline.QUIT)
    assert lifeline.last_exit(exit_file) == lifeline.QUIT


def test_only_real_evidence_counts_as_a_crash(tmp_path, watched):
    exit_file, crash = tmp_path / "lifeline.json", tmp_path / "crash.log"
    lifeline.watch_exit(crash, exit_file)
    assert lifeline.last_exit(exit_file, crash) == lifeline.RUNNING
    with crash.open("a", encoding="utf-8") as f:
        f.write("Fatal Python error: Segmentation fault\n")  # what faulthandler writes on a hard crash
    assert lifeline.last_exit(exit_file, crash) == lifeline.CRASHED
    lifeline.mark_exit(lifeline.CRASHED)
    assert lifeline.last_exit(exit_file) == lifeline.CRASHED


def test_a_record_from_before_this_boot_never_counts(tmp_path, watched):
    exit_file = tmp_path / "lifeline.json"
    lifeline.mark_exit(lifeline.CRASHED, exit_file)
    assert lifeline.last_exit(exit_file, booted=lifeline.time.time() + 60) is None


def test_a_stop_by_voice_holds_across_a_reboot(tmp_path):
    later = lifeline.time.time() + 60  # the PC booted after the record
    quit_file, flagged, other = tmp_path / "q.json", tmp_path / "f.json", tmp_path / "r.json"
    lifeline.mark_exit(lifeline.QUIT, quit_file)
    lifeline.mark_exit(lifeline.RUNNING, flagged, **{lifeline.VOICE_STOP: True})
    lifeline.mark_exit(lifeline.RUNNING, other)
    assert lifeline.last_exit(quit_file, booted=later) == lifeline.QUIT
    assert lifeline.last_exit(flagged, booted=later) == lifeline.QUIT
    assert lifeline.last_exit(other, booted=later) is None  # a kill before the reboot may restart


def test_a_window_closed_during_an_update_is_recorded_as_the_update(tmp_path, monkeypatch):
    monkeypatch.setattr(lifeline, "_updating", [])
    record = tmp_path / "lifeline.json"
    lifeline.mark_exit(lifeline.CLOSED, record)
    assert lifeline.last_exit(record, booted=0.0) == lifeline.CLOSED
    lifeline.mark_update(record)
    lifeline.mark_exit(lifeline.CLOSED, record)  # keep-running must not restart ARVEX over the updater
    assert lifeline.last_exit(record, booted=0.0) == lifeline.UPDATE


def test_tests_never_write_the_real_record(watched, tmp_path):
    assert lifeline.EXIT_FILE.parent == tmp_path  # tests/conftest.py points it here


def test_console_events_say_quit_closed_or_shutdown():
    assert lifeline.EVENT_EXIT[0] == lifeline.EVENT_EXIT[1] == lifeline.QUIT  # Ctrl+C and Ctrl+Break: Dilshan's quit
    assert lifeline.EVENT_EXIT[2] == lifeline.CLOSED  # #1579: something else may have closed the window
    assert lifeline.EVENT_EXIT[6] == lifeline.SHUTDOWN


def test_a_closed_window_stays_closed_after_mains_last_quit(tmp_path, watched):
    """#1579: main() writes QUIT as it ends; after the window was closed that must not read as Dilshan's quit."""
    exit_file = tmp_path / "lifeline.json"
    lifeline.watch_exit(tmp_path / "crash.log", exit_file)
    lifeline.mark_exit(lifeline.EVENT_EXIT[2])  # the console handler
    lifeline.mark_exit(lifeline.QUIT)  # main()'s last line
    assert lifeline.last_exit(exit_file) == lifeline.CLOSED
    assert not lifeline.stopped_by_owner(exit_file, booted=0)


def test_a_closed_window_from_another_run_doesnt_hold_this_runs_quit(tmp_path):
    import json

    exit_file = tmp_path / "lifeline.json"
    exit_file.write_text(json.dumps({"state": "closed", "pid": -1, "at": lifeline.time.time()}), encoding="utf-8")
    lifeline.mark_exit(lifeline.QUIT, exit_file)
    assert lifeline.last_exit(exit_file) == lifeline.QUIT


def _record(path, **fields):
    import json

    path.write_text(json.dumps({"pid": -1, "at": lifeline.time.time(), **fields}), encoding="utf-8")
    return path


@pytest.mark.parametrize("fields, by_owner", [
    ({"state": "quit"}, True),  # Ctrl+C, a normal end
    ({"state": "shutdown"}, True),
    ({"state": "running", "voice_stop": True}, True),  # "ARVEX, stop", then killed
    ({"state": "crashed", "autopilot_off": True}, True),  # "stop the autopilot", then a crash
    ({"state": "quit", "startup_error": True}, False),  # a port or setting problem stopped it, not Dilshan
    ({"state": "running"}, False),  # killed, or a console close Windows didn't report
    ({"state": "closed"}, False),
    ({"state": "crashed"}, False),
    ({"state": "update"}, False),  # the updater should have brought it back
    ({"state": "quit", "voice_stop": False}, True),
])
def test_stopped_by_owner_only_for_dilshans_own_stops(tmp_path, fields, by_owner):
    assert lifeline.stopped_by_owner(_record(tmp_path / "lifeline.json", **fields), booted=0) is by_owner


def test_stopped_by_owner_is_false_for_no_record_or_a_broken_one(tmp_path):
    path = tmp_path / "lifeline.json"
    assert lifeline.stopped_by_owner(path, booted=0) is False
    path.write_text("{oops", encoding="utf-8")
    assert lifeline.stopped_by_owner(path, booted=0) is False
    path.write_text('{"state": "quit", "at": "soon"}', encoding="utf-8")
    assert lifeline.stopped_by_owner(path, booted=0) is False


def test_a_quit_before_this_boot_counts_only_when_asked(tmp_path):
    """#1579 Q3: he quit, then shut the PC down: no push the next morning (the starter passes any_boot)."""
    path = _record(tmp_path / "lifeline.json", state="quit")
    later = lifeline.time.time() + 60
    assert lifeline.stopped_by_owner(path, booted=later) is False
    assert lifeline.stopped_by_owner(path, booted=later, any_boot=True) is True
    _record(path, state="running")  # the PC went off under a running ARVEX
    assert lifeline.stopped_by_owner(path, booted=later, any_boot=True) is False


def test_a_broken_exit_file_reads_as_unknown(tmp_path):
    bad = tmp_path / "lifeline.json"
    bad.write_text("{oops", encoding="utf-8")
    assert lifeline.last_exit(bad) is None
    bad.write_text('{"state": "weird"}', encoding="utf-8")
    assert lifeline.last_exit(bad) is None


def test_after_a_voice_stop_any_ending_counts_as_a_quit(tmp_path, watched):
    """G#416: "ARVEX, stop" then a crash or a kill: the starter must not open ARVEX again."""
    exit_file, crash = tmp_path / "lifeline.json", tmp_path / "crash.log"
    lifeline.watch_exit(crash, exit_file)
    lifeline.mark_voice_stop(True)
    assert lifeline.last_exit(exit_file, crash) == lifeline.QUIT  # killed while stopped
    with crash.open("a", encoding="utf-8") as f:
        f.write("Fatal Python error: Segmentation fault\n")
    assert lifeline.last_exit(exit_file, crash) == lifeline.QUIT  # even with crash evidence
    lifeline.mark_exit(lifeline.CRASHED)  # the flag survives the crash record of this same run
    assert lifeline.last_exit(exit_file) == lifeline.QUIT


def test_resume_clears_the_voice_stop(tmp_path, watched):
    exit_file = tmp_path / "lifeline.json"
    lifeline.watch_exit(tmp_path / "crash.log", exit_file)
    lifeline.mark_voice_stop(True)
    lifeline.mark_voice_stop(False)
    lifeline.mark_exit(lifeline.CRASHED)
    assert lifeline.last_exit(exit_file) == lifeline.CRASHED


def test_a_voice_stop_from_another_run_is_not_carried_over(tmp_path, watched):
    import json

    exit_file = tmp_path / "lifeline.json"
    exit_file.write_text(json.dumps({"state": "running", "pid": -1, "at": lifeline.time.time(), "voice_stop": True}),
                         encoding="utf-8")
    lifeline.mark_exit(lifeline.CRASHED, exit_file)  # a new run (another pid) crashing is a real crash
    assert lifeline.last_exit(exit_file) == lifeline.CRASHED


def test_a_voice_stop_before_this_run_wrote_its_record_writes_nothing(tmp_path, watched):
    import json

    exit_file = tmp_path / "lifeline.json"
    old = {"state": "quit", "pid": -1, "at": lifeline.time.time()}
    exit_file.write_text(json.dumps(old), encoding="utf-8")
    lifeline.mark_voice_stop(True, exit_file)
    assert json.loads(exit_file.read_text(encoding="utf-8")) == old


def test_stop_the_autopilot_by_voice_keeps_arvex_closed_after_a_crash(tmp_path, watched):
    """G#416 review: "stop the autopilot" also tells the starter not to reopen ARVEX; "start" takes it back."""
    exit_file = tmp_path / "lifeline.json"
    lifeline.watch_exit(tmp_path / "crash.log", exit_file)
    lifeline.mark_autopilot_off(True)
    lifeline.mark_exit(lifeline.CRASHED)
    assert lifeline.last_exit(exit_file) == lifeline.QUIT
    lifeline.mark_autopilot_off(False)
    lifeline.mark_exit(lifeline.CRASHED)
    assert lifeline.last_exit(exit_file) == lifeline.CRASHED
# ---------------------------------------------------------------- G#694


@pytest.mark.parametrize("added, crashed", [
    ("Fatal Python error: Segmentation fault\n", True),
    ("Windows fatal exception: access violation\n\nCurrent thread 0x1 (most recent call first):\n", True),
    ("Windows fatal exception: stack overflow\n", True),
    ("Windows fatal exception: code 0xc0000409\n", True),
    ("Windows fatal exception: code 0xe06d7363\n\nThread 0x1 (most recent call first):\n", False),  # caught C++
    ("Windows fatal exception: code 0x8001010d\n", False),  # a COM call, caught
    ("--- ARVEX process 99 started 2026-10-28 10:00:00 ---\n", False),  # another run's start line
    ("", False),
])
def test_only_a_real_fatal_report_counts_as_a_crash(tmp_path, watched, added, crashed):
    exit_file, crash = tmp_path / "lifeline.json", tmp_path / "crash.log"
    lifeline.watch_exit(crash, exit_file)
    with crash.open("a", encoding="utf-8") as f:
        f.write(added)
    assert lifeline.last_exit(exit_file, crash) == (lifeline.CRASHED if crashed else lifeline.RUNNING)


def test_a_fatal_report_from_before_this_run_does_not_count(tmp_path, watched):
    exit_file, crash = tmp_path / "lifeline.json", tmp_path / "crash.log"
    crash.write_text("Fatal Python error: Segmentation fault\n", encoding="utf-8")  # last week's
    lifeline.watch_exit(crash, exit_file)
    assert lifeline.last_exit(exit_file, crash) == lifeline.RUNNING


def test_a_second_copy_leaves_the_running_ones_record_and_crash_log_alone(tmp_path, watched, monkeypatch, caplog):
    import json

    exit_file, crash = tmp_path / "lifeline.json", tmp_path / "crash.log"
    first = {"state": "running", "pid": 4242, "at": lifeline.time.time(), "crash_size": 0}
    exit_file.write_text(json.dumps(first), encoding="utf-8")
    crash.write_text("", encoding="utf-8")
    monkeypatch.setattr(lifeline, "pid_alive", lambda pid: pid == 4242)
    with caplog.at_level(logging.WARNING, logger="arvex.lifeline"):
        lifeline.watch_exit(crash, exit_file)
    assert "Another ARVEX (process 4242) is already running" in caplog.text
    assert lifeline.previous_exit() == lifeline.RUNNING  # so the room show never counts it as attended (#1719)
    lifeline.mark_exit(lifeline.QUIT)  # the second copy stops: "Is ARVEX already running?"
    assert json.loads(exit_file.read_text(encoding="utf-8")) == first
    assert crash.read_text(encoding="utf-8") == ""  # no start line that could look like the first one's crash
    assert lifeline.last_exit(exit_file, crash) == lifeline.RUNNING


def test_a_dead_or_old_record_is_taken_over(tmp_path, watched, monkeypatch):
    import json

    exit_file = tmp_path / "lifeline.json"
    exit_file.write_text(json.dumps({"state": "running", "pid": 4242, "at": lifeline.time.time()}), encoding="utf-8")
    monkeypatch.setattr(lifeline, "pid_alive", lambda pid: False)  # it was killed
    lifeline.watch_exit(tmp_path / "crash.log", exit_file)
    assert json.loads(exit_file.read_text(encoding="utf-8"))["pid"] == lifeline.os.getpid()


def test_pid_alive():
    import os

    assert not lifeline.pid_alive(os.getpid()) and not lifeline.pid_alive(0) and not lifeline.pid_alive(-5)
    if os.name != "nt":
        assert lifeline.pid_alive(os.getppid())

"""The incident log (#1450): one line per source and kind, read from the glitch list and the last run's record."""

import hashlib
import json
import logging
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from arvex import glitches, lifeline
from arvex.glitches import Glitch, GlitchLog
from arvex.watch import incidents
from arvex.watch.incidents import GUARDED, MANUAL, OPEN, IncidentLog

TZ = timezone(timedelta(hours=11))
T0 = datetime(2026, 11, 12, 9, 0, 0, tzinfo=TZ)


@pytest.fixture(autouse=True)
def _fresh_warnings():
    incidents._warned.clear()
    yield
    incidents._warned.clear()


@pytest.fixture
def ilog(tmp_path):
    return IncidentLog(tmp_path / "incidents.jsonl")


def add_glitch(path, at, kind, **detail):
    GlitchLog(path).append(Glitch(at.isoformat(timespec="seconds"), kind, detail))


def test_fifty_identical_records_are_one_incident(ilog):
    for i in range(50):
        ilog.record("arvex", "face_closed", "face closed", T0 + timedelta(seconds=i))
    rows = ilog.all()
    assert len(rows) == 1 and rows[0].count == 50 and rows[0].status == OPEN
    assert rows[0].first_seen.startswith("2026-11-12T09:00:00") and rows[0].last_seen.startswith("2026-11-12T09:00:49")
    assert len(ilog.path.read_text().splitlines()) == 1


def test_incident_id_is_stable_and_not_a_security_hash(monkeypatch):
    # Ids already written to data/incidents.jsonl must keep matching.
    assert incidents.incident_id("arvex", "face_closed") == (
        "inc-" + hashlib.sha1(b"arvex|face_closed", usedforsecurity=False).hexdigest()[:8]
    )
    seen = {}
    real = hashlib.sha1

    def spy(data, **kwargs):
        seen.update(kwargs)
        return real(data, **kwargs)

    monkeypatch.setattr(incidents.hashlib, "sha1", spy)
    incidents.incident_id("arvex", "face_closed")
    assert seen.get("usedforsecurity") is False  # the CI security scan (bandit B324) needs this


def test_different_kinds_and_sources_are_separate(ilog):
    ilog.record("arvex", "face_closed", "x", T0)
    ilog.record("arvex", "phone_dropped", "x", T0)
    ilog.record("lifeline", "face_closed", "x", T0)
    assert len(ilog.all()) == 3


def test_a_guarded_incident_that_repeats_reopens(ilog):
    ilog.record("arvex", "face_closed", "x", T0)
    guarded = [r.__class__(**{**r.__dict__, "status": GUARDED, "guard": "tests/x.py"}) for r in ilog.all()]
    ilog._write(guarded)
    again = ilog.record("arvex", "face_closed", "x", T0 + timedelta(minutes=1))
    assert again.status == OPEN and again.count == 2 and again.guard == "tests/x.py"


def test_a_manual_incident_stays_manual(ilog):
    ilog.record("arvex", "k", "x", T0)
    ilog._write([r.__class__(**{**r.__dict__, "status": MANUAL}) for r in ilog.all()])
    assert ilog.record("arvex", "k", "x", T0).status == MANUAL
    assert ilog.open() == []


def test_the_log_is_capped_and_drops_guarded_first(ilog):
    rows = []
    for i in range(incidents.MAX_INCIDENTS):
        rows = incidents.merge(rows, "arvex", f"k{i}", "x", T0 + timedelta(seconds=i))
    rows[5] = rows[5].__class__(**{**rows[5].__dict__, "status": GUARDED})
    rows = incidents.merge(rows, "arvex", "new", "x", T0 + timedelta(hours=1))
    assert len(rows) == incidents.MAX_INCIDENTS
    assert "k5" not in {r.kind for r in rows} and "new" in {r.kind for r in rows}


def test_a_glitch_and_a_crash_both_become_incidents(tmp_path, ilog):
    gpath = tmp_path / "glitches.jsonl"
    add_glitch(gpath, T0, "phone_dropped")
    assert incidents.sync_glitches(ilog, GlitchLog(gpath)) == 1

    exit_file, crash_file = tmp_path / "lifeline.json", tmp_path / "crash.log"
    exit_file.write_text(json.dumps({"state": "crashed", "at": 1_762_900_000.0, "pid": 1}))
    assert incidents.note_last_run(crash_file, ilog, exit_file) is True
    kinds = {(r.source, r.kind) for r in ilog.open()}
    assert kinds == {("arvex", "phone_dropped"), ("lifeline", "crash:error")}


def test_a_hard_crash_is_a_fatal_incident(tmp_path, ilog):
    exit_file, crash_file = tmp_path / "lifeline.json", tmp_path / "crash.log"
    crash_file.write_text("--- start ---\n")
    exit_file.write_text(json.dumps({"state": "running", "at": 1_762_900_000.0, "pid": 1,
                                     "crash_size": crash_file.stat().st_size}))
    crash_file.write_text("--- start ---\nFatal Python error: Segmentation fault\n")
    assert incidents.note_last_run(crash_file, ilog, exit_file)
    assert [r.kind for r in ilog.open()] == ["crash:fatal"]


@pytest.mark.parametrize("state", ["running", "quit", "shutdown", "update"])
def test_normal_endings_are_not_incidents(tmp_path, ilog, state):
    exit_file = tmp_path / "lifeline.json"
    exit_file.write_text(json.dumps({"state": state, "at": 1_762_900_000.0, "pid": 1}))
    assert incidents.note_last_run(tmp_path / "crash.log", ilog, exit_file) is False
    assert ilog.all() == []


def test_the_same_crash_read_twice_counts_once(tmp_path, ilog):
    exit_file = tmp_path / "lifeline.json"
    exit_file.write_text(json.dumps({"state": "crashed", "at": 1_762_900_000.0, "pid": 1}))
    assert incidents.note_last_run(tmp_path / "crash.log", ilog, exit_file)
    assert not incidents.note_last_run(tmp_path / "crash.log", ilog, exit_file)
    assert ilog.all()[0].count == 1


def test_two_syncs_at_once_count_each_glitch_once(tmp_path, ilog, monkeypatch):
    gpath = tmp_path / "glitches.jsonl"
    for i in range(3):
        add_glitch(gpath, T0 + timedelta(seconds=i), "phone_dropped")
    real_state = ilog.state

    def slow_state():
        state = real_state()
        time.sleep(0.1)  # both threads would hold the same stale cursor without the lock
        return state

    monkeypatch.setattr(ilog, "state", slow_state)
    results = []
    threads = [threading.Thread(target=lambda: results.append(incidents.sync_glitches(ilog, GlitchLog(gpath))))
               for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == [0, 3]
    assert ilog.all()[0].count == 3


def test_the_cursor_is_written_atomically(ilog, monkeypatch):
    ilog.save_state({"glitch_n": 1})

    def boom(src, dst):
        raise OSError("killed")

    monkeypatch.setattr(incidents.os, "replace", boom)
    with pytest.raises(OSError):
        ilog.save_state({"glitch_n": 2})
    assert ilog.state() == {"glitch_n": 1}  # the old cursor is whole, never half-written


def test_syncing_twice_does_not_double_count(tmp_path, ilog):
    gpath = tmp_path / "glitches.jsonl"
    add_glitch(gpath, T0, "phone_dropped")
    add_glitch(gpath, T0, "phone_dropped")  # same second
    assert incidents.sync_glitches(ilog, GlitchLog(gpath)) == 2
    assert incidents.sync_glitches(ilog, GlitchLog(gpath)) == 0
    add_glitch(gpath, T0, "phone_dropped")  # a third in that second, written later
    add_glitch(gpath, T0 + timedelta(seconds=5), "phone_dropped")
    assert incidents.sync_glitches(ilog, GlitchLog(gpath)) == 2
    assert ilog.all()[0].count == 4


def test_private_text_never_reaches_the_file(tmp_path, ilog):
    gpath = tmp_path / "glitches.jsonl"
    msg = r"Heard: call mum at 5 in C:\Users\Dilshan\Desktop"
    add_glitch(gpath, T0, "warning", logger=r"arvex.C:\Users\Dilshan\x", message=msg, transcript="call mum at 5")
    with open(gpath, "a", encoding="utf-8") as f:  # a hand-edited line with a longer message
        f.write(json.dumps({"at": T0.isoformat(), "kind": "error",
                            "detail": {"logger": "arvex.brain", "message": "Reply was: secret words"}}) + "\n")
    incidents.sync_glitches(ilog, GlitchLog(gpath))
    text = ilog.path.read_text(encoding="utf-8") + ilog.state_path.read_text(encoding="utf-8")
    for planted in ("call mum", "Dilshan", "secret words", "Desktop"):
        assert planted not in text
    assert "~" in text


def test_clean_cuts_user_paths_and_length():
    assert incidents.clean(r"at C:\Users\Bob\x and /home/bob/y and /Users/bob/z") == "at ~\\x and ~/y and ~/z"
    assert len(incidents.clean("a" * 500)) == incidents.SUMMARY_KEEP


@pytest.mark.parametrize("content", [None, "", "not json", "[1, 2]"])
def test_a_missing_empty_or_broken_lifeline_is_skipped_with_one_warning(tmp_path, ilog, caplog, content):
    exit_file = tmp_path / "lifeline.json"
    if content is not None:
        exit_file.write_text(content)
    with caplog.at_level(logging.WARNING):
        assert incidents.note_last_run(tmp_path / "crash.log", ilog, exit_file) is False
        assert incidents.note_last_run(tmp_path / "crash.log", ilog, exit_file) is False
    assert len([r for r in caplog.records if "skipped" in r.getMessage()]) == 1
    assert ilog.all() == []


@pytest.mark.parametrize("content", [None, "", "garbage\n{not json\n"])
def test_a_missing_empty_or_broken_glitch_list_is_skipped_with_one_warning(tmp_path, ilog, caplog, content):
    gpath = tmp_path / "glitches.jsonl"
    if content is not None:
        gpath.write_text(content)
    with caplog.at_level(logging.WARNING):
        assert incidents.sync_glitches(ilog, GlitchLog(gpath)) == 0
        assert incidents.sync_glitches(ilog, GlitchLog(gpath)) == 0
    assert len([r for r in caplog.records if "skipped" in r.getMessage()]) == 1


def test_an_unreadable_glitch_list_is_skipped(tmp_path, ilog, monkeypatch, caplog):
    def boom(path):
        raise PermissionError

    monkeypatch.setattr(glitches, "_read_rows", boom)
    assert incidents.sync_glitches(ilog, GlitchLog(tmp_path / "g.jsonl")) == 0
    assert "PermissionError" in caplog.text


def test_note_last_run_never_raises(tmp_path, monkeypatch, caplog):
    def boom(path):
        raise RuntimeError("disk")

    monkeypatch.setattr(lifeline, "_read", boom)
    assert incidents.note_last_run(tmp_path / "crash.log", IncidentLog(tmp_path / "i.jsonl"),
                                   tmp_path / "l.json") is False
    assert "RuntimeError" in caplog.text


def test_bad_lines_in_the_incident_file_are_skipped(ilog):
    ilog.record("arvex", "face_closed", "x", T0)
    with open(ilog.path, "a", encoding="utf-8") as f:
        f.write("junk\n{\"status\": \"open\"}\n[1]\n")
    assert len(ilog.all()) == 1


def test_error_glitches_are_kept_apart_by_logger_and_template():
    a = incidents.from_glitch(Glitch("x", "error", {"logger": "arvex.tts", "message": "Edge failed: details"}))
    b = incidents.from_glitch(Glitch("x", "error", {"logger": "arvex.stt", "message": "Edge failed: details"}))
    assert a[1] == "error:arvex.tts:Edge failed" and a[1] != b[1]

"""PRIVATE's activity probe (#1665): only an idle-seconds number is written. Fake readings, no real input."""

import importlib.util
import json
import pathlib

spec = importlib.util.spec_from_file_location(
    "activity_probe", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "activity_probe.py")
ap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ap)


def test_idle_seconds_across_the_49_day_tick_wrap():
    assert ap.idle_seconds(125_000, 5_000) == 120
    assert ap.idle_seconds(3_000, 0xFFFFFFFF - 1_999) == 5  # the tick wrapped past zero


def test_probe_writes_only_idle_seconds_and_the_time(tmp_path):
    path = tmp_path / "sub" / "activity.json"
    assert ap.probe(path, read=lambda: 312, now=lambda: 1_800_000_000.5)
    assert json.loads(path.read_text(encoding="utf-8")) == {"idle_s": 312, "at": 1_800_000_000}


def test_no_reading_writes_nothing(tmp_path):
    path = tmp_path / "activity.json"
    assert not ap.probe(path, read=lambda: None)
    assert not path.exists()


def test_read_off_windows_is_none():
    if not hasattr(ap.ctypes, "windll"):
        assert ap.read() is None

"""The voice clone spike harness, with a stub engine: no model, microphone or speakers."""

import importlib.util
from pathlib import Path

import pytest

_PATH = Path(__file__).parent.parent / "prototypes" / "voice-clone" / "clone_spike.py"
_spec = importlib.util.spec_from_file_location("clone_spike", _PATH)
spike = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(spike)


class StubEngine:
    name = "stub"
    device = "CPU"

    def load(self):
        pass

    def speak(self, text, reference, out_path):
        out_path.write_bytes(b"RIFF")
        return 0.25


class MissingEngine(StubEngine):
    name = "missing"

    def load(self):
        raise spike.EngineUnavailable("not installed")


def test_runs_every_sentence_and_reports_timing(tmp_path):
    lines = []
    rows = spike.run([StubEngine()], tmp_path / "ref.wav", tmp_path / "out", log=lines.append)
    assert [r["sentence"] for r in rows] == ["short", "medium", "long"]
    assert all(r["ms"] == 250 and r["device"] == "CPU" for r in rows)
    assert (tmp_path / "out" / "stub_short.wav").exists()
    assert any("250 ms" in line and "CPU" in line for line in lines)


def test_unavailable_engine_is_skipped_not_fatal(tmp_path):
    rows = spike.run([MissingEngine(), StubEngine()], tmp_path / "ref.wav", tmp_path / "out", log=lambda _: None)
    assert rows[0] == {"engine": "missing", "skipped": "not installed"}
    assert len(rows) == 4


def test_missing_recording_stops_with_clear_message(tmp_path):
    with pytest.raises(SystemExit) as exc:
        spike.main([str(tmp_path / "nope.wav")])
    assert "not found" in str(exc.value)


def test_unknown_engine_rejected(tmp_path):
    ref = tmp_path / "ref.wav"
    ref.write_bytes(b"RIFF")
    with pytest.raises(SystemExit) as exc:
        spike.main([str(ref), "--engines", "bogus"])
    assert "Unknown engine" in str(exc.value)


def test_arvex_does_not_import_the_spike():
    for path in (Path(__file__).parent.parent / "arvex").rglob("*.py"):
        assert "clone_spike" not in path.read_text(encoding="utf-8")

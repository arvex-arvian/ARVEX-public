"""PRIVATE's pause (#1665): reading the probe file, saving the state and `--status`. Fakes only, no real runner."""

import importlib.util
import json
import pathlib
import sys

spec = importlib.util.spec_from_file_location(
    "private_pause", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "private_pause.py")
pp = importlib.util.module_from_spec(spec)
sys.modules["private_pause"] = pp  # dataclasses look their module up by name
spec.loader.exec_module(pp)

NOW = 1_800_000_000.0
MIN = 60


class FakeWin:
    """A runner with one job running: Ctrl+C is all this file needs."""

    def __init__(self):
        self.calls = []

    def find_pid(self, name):
        return 100

    def ctrl_c(self, pid):
        self.calls.append("ctrl_c")
        return True


def test_read_treats_missing_stale_and_broken_probe_files_as_unknown(tmp_path):
    path = tmp_path / "activity.json"
    assert pp.read(NOW, path, mem=lambda: 6.0).idle_s is None
    path.write_text(json.dumps({"idle_s": 30, "at": NOW - 4 * MIN}), encoding="utf-8")
    assert pp.read(NOW, path, mem=lambda: 6.0).idle_s is None
    path.write_text(json.dumps({"idle_s": 30, "at": NOW + 10 * MIN}), encoding="utf-8")
    assert pp.read(NOW, path, mem=lambda: 6.0).idle_s is None
    path.write_text(json.dumps({"idle_s": "x", "at": NOW}), encoding="utf-8")
    assert pp.read(NOW, path, mem=lambda: 6.0).idle_s is None
    path.write_text("{cut off", encoding="utf-8")
    assert pp.read(NOW, path, mem=lambda: 6.0).idle_s is None
    path.write_text(json.dumps({"idle_s": 30, "at": NOW - MIN}), encoding="utf-8")
    assert pp.read(NOW, path, mem=lambda: 6.0) == pp.Reading(30, NOW - MIN, 6.0)


def test_main_saves_state_and_status_prints_it(tmp_path, capsys):
    state = tmp_path / "state.json"
    win, log = FakeWin(), []
    assert pp.main([], win=win, now=lambda: NOW, log=log.append, state_path=state,
                   reader=lambda t: pp.Reading(0, t, 6.0)) == 0
    assert win.calls == ["ctrl_c"]
    assert json.loads(state.read_text(encoding="utf-8"))["mode"] == "draining"
    assert pp.main(["--status"], state_path=state, log=log.append) == 0
    assert "PRIVATE: paused (in use) since" in capsys.readouterr().out


def test_main_skips_a_round_when_the_process_list_fails(tmp_path):
    win, log = FakeWin(), []
    win.find_pid = lambda name: (_ for _ in ()).throw(RuntimeError("could not list processes"))
    assert pp.main([], win=win, now=lambda: NOW, log=log.append, state_path=tmp_path / "s.json",
                   reader=lambda t: pp.Reading(0, t, 6.0)) == 1
    assert "skipped" in log[-1] and win.calls == []


def test_the_log_file_is_cut_when_it_grows_past_its_cap(tmp_path):
    path = tmp_path / "private_pause.log"
    path.write_text("x" * (pp.LOG_MAX + 1), encoding="utf-8")
    pp.file_log("runner started with 3 jobs at once", path)
    assert path.stat().st_size < 100 and (tmp_path / "private_pause.log.old").exists()

"""Disk watch (#1619): no real disk, Docker or phone."""

import importlib.util
import json
import pathlib

import pytest

spec = importlib.util.spec_from_file_location(
    "disk_watch", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "disk_watch.py")
dw = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dw)

GB = 2**30
NOW = 1_000_000


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(dw, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(dw, "upkeep", lambda *a: "")  # the daily prune has its own tests (#1691)


class Fake:
    def __init__(self, ok=True):
        self.pushed, self.logs, self.ran, self.ok = [], [], [], ok

    def push(self, title, msg):
        self.pushed.append((title, msg))

    def log(self, msg):
        self.logs.append(msg)

    def run(self, args):
        self.ran.append(args)
        return self.ok


def sizes():
    return {"Docker": 60 * GB, "office logs": 2 * GB, "runner work folders": 5 * GB}


def test_enough_room_does_nothing():
    f = Fake()
    assert dw.check(f.push, f.log, NOW, free=25, sizes=sizes, run=f.run) == "ok"
    assert f.pushed == [] and f.ran == []


def test_under_25_gb_prunes_and_pushes_the_biggest_place():
    f = Fake()
    assert dw.check(f.push, f.log, NOW, free=19, sizes=sizes, run=f.run) == "warned"
    assert len(f.pushed) == 1
    msg = f.pushed[0][1]
    assert "Biggest: Docker" in msg and "60.0 GB" in msg and "19 GB free" in msg and "compacted" in msg
    assert f.ran == dw.PRUNES


def test_prunes_never_touch_volumes_or_used_images():
    flat = [" ".join(a) for a in dw.PRUNES]
    assert flat == ["builder prune -f --filter until=72h", "image prune -f"]


def test_pushes_and_prunes_once_per_two_hours():
    f = Fake()  # 20 to 25 GB: the #1529 guard is quiet here, so the watch pushes again every 2 hours
    dw.check(f.push, f.log, NOW, free=22, sizes=sizes, run=f.run)
    assert dw.check(f.push, f.log, NOW + 3600, free=21, sizes=sizes, run=f.run) == "quiet"
    assert len(f.pushed) == 1 and len(f.ran) == len(dw.PRUNES)
    assert dw.check(f.push, f.log, NOW + dw.REPEAT + 1, free=21, sizes=sizes, run=f.run) == "warned"
    assert len(f.pushed) == 2 and len(f.ran) == 2 * len(dw.PRUNES)


def test_state_that_cannot_be_saved_never_pushes_every_round(tmp_path, monkeypatch):
    monkeypatch.setattr(dw, "STATE", tmp_path / "missing" / "state.json")
    f = Fake()
    for i in range(3):
        assert dw.check(f.push, f.log, NOW + i, free=19, sizes=sizes, run=f.run) == "quiet"
    assert f.pushed == [] and f.ran == []
    assert sum("could not save its state" in line for line in f.logs) == 3


def test_failing_prune_and_failing_measure_still_push():
    f = Fake(ok=False)

    def boom():
        raise OSError("secret path")

    assert dw.check(f.push, f.log, NOW, free=10, sizes=boom, run=f.run) == "warned"
    msg = f.pushed[0][1]
    assert "0 of 2 steps" in msg and "could not be measured" in msg
    assert any("OSError" in line for line in f.logs) and not any("secret path" in line for line in f.logs)


def test_back_to_normal_clears_state_and_logs_once():
    f = Fake()
    dw.check(f.push, f.log, NOW, free=19, sizes=sizes, run=f.run)
    assert dw.check(f.push, f.log, NOW + 10, free=40, sizes=sizes, run=f.run) == "ok"
    assert json.loads(dw.STATE.read_text(encoding="utf-8")) == {}
    dw.check(f.push, f.log, NOW + 20, free=40, sizes=sizes, run=f.run)
    assert sum("back to normal" in line for line in f.logs) == 1
    assert dw.check(f.push, f.log, NOW + 30, free=19, sizes=sizes, run=f.run) == "warned"


def test_unreadable_free_space_is_logged_not_fatal(monkeypatch):
    monkeypatch.setattr(dw, "free_gb", lambda: None)
    f = Fake()
    assert dw.check(f.push, f.log, NOW, sizes=sizes, run=f.run) == ""
    assert f.pushed == [] and f.ran == []


def test_folder_bytes_sums_files_and_gives_up_over_budget(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "x").write_bytes(b"12345")
    (tmp_path / "y").write_bytes(b"123")
    assert dw.folder_bytes(str(tmp_path), deadline=float("inf")) == 8
    assert dw.folder_bytes(str(tmp_path), deadline=0) is None
    assert dw.folder_bytes(str(tmp_path / "missing"), deadline=float("inf")) is None


def test_parse_size_reads_docker_sizes():
    assert dw.parse_size("1.5GB") == 1.5e9
    assert dw.parse_size("200MB") == 2e8
    with pytest.raises(ValueError):
        dw.parse_size("n/a")


def test_push_names_the_places_it_could_not_measure():
    f = Fake()
    dw.check(f.push, f.log, NOW, free=22, sizes=lambda: {"Docker": 60 * GB}, run=f.run)
    msg = f.pushed[0][1]
    assert ("Not measured: runner work folders, office logs, Gitea backups, ARVEX logs, pip cache, "
            "Claude session logs, temp folder, Docker's disk file.") in msg
    full = {**{name: GB for name in dw.PLACES}, "Docker": 60 * GB, dw.DOCKER_FILE: 61 * GB}
    assert "Not measured" not in dw.message(22, full, 2)


def test_measure_over_budget_leaves_places_out(monkeypatch):
    monkeypatch.setattr(dw, "BUDGET", -1)
    monkeypatch.setattr(dw, "docker_bytes", lambda: 60 * GB)
    monkeypatch.setattr(dw, "docker_file", lambda: 70 * GB)  # a file's size: no walk, so no budget
    monkeypatch.setattr(dw, "PLACES", {"runner work folders": str(pathlib.Path(__file__).parent)})
    assert dw.measure() == {"Docker": 60 * GB, dw.DOCKER_FILE: 70 * GB}


def test_under_20_gb_pushes_once_per_low_spell_then_only_prunes():
    f = Fake()
    assert dw.check(f.push, f.log, NOW, free=22, sizes=sizes, run=f.run) == "warned"
    assert dw.check(f.push, f.log, NOW + dw.REPEAT + 1, free=18, sizes=sizes, run=f.run) == "pruned"
    assert len(f.pushed) == 1 and len(f.ran) == 2 * len(dw.PRUNES)
    assert dw.check(f.push, f.log, NOW + 2 * dw.REPEAT + 2, free=21, sizes=sizes, run=f.run) == "warned"
    assert len(f.pushed) == 2


def test_first_round_under_20_gb_still_pushes_the_sizes():
    f = Fake()
    assert dw.check(f.push, f.log, NOW, free=12, sizes=sizes, run=f.run) == "warned"
    assert "Biggest: Docker" in f.pushed[0][1]


@pytest.mark.parametrize("bad", ["yesterday", None, True, [1]])
def test_hand_edited_state_counts_as_never_pushed(bad):
    dw.STATE.write_text(json.dumps({"low": True, "pushed": bad}), encoding="utf-8")
    f = Fake()
    assert dw.check(f.push, f.log, NOW, free=19, sizes=sizes, run=f.run) == "warned"
    assert len(f.pushed) == 1


def test_back_to_normal_with_unwritable_state_is_logged_not_raised(tmp_path, monkeypatch):
    monkeypatch.setattr(dw, "load", lambda: {"low": True})
    monkeypatch.setattr(dw, "STATE", tmp_path / "missing" / "state.json")
    f = Fake()
    assert dw.check(f.push, f.log, NOW, free=40, sizes=sizes, run=f.run) == "ok"
    assert any("could not save its state" in line for line in f.logs)

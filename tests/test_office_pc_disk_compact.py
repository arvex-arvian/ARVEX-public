"""Disk watch's compact check (#1691): the space a prune frees stays in Docker's disk file until it is compacted.

No real disk, Docker, diskpart or phone."""

import importlib.util
import pathlib
import sys
import types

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
    monkeypatch.setattr(dw, "upkeep", lambda *a: "")  # the daily prune has its own tests (test_office_pc_disk_upkeep)


class Fake:
    def __init__(self):
        self.pushed, self.logs, self.ran = [], [], []

    def push(self, title, msg):
        self.pushed.append((title, msg))

    def log(self, msg):
        self.logs.append(msg)

    def run(self, args):
        self.ran.append(args)
        return True


def low(file_gb, used_gb):
    return lambda: {dw.DOCKER_FILE: file_gb * GB, "Docker": used_gb * GB, "temp folder": 3 * GB}


def test_a_bloated_docker_file_pushes_the_one_compact_command_and_never_compacts_itself():
    f = Fake()
    assert dw.check(f.push, f.log, NOW, free=12, sizes=low(80, 30), run=f.run) == "warned"
    msg = f.pushed[0][1]
    assert "Biggest: Docker's disk file" in msg and "up to about 50 GB back to C:" in msg
    assert f'python "{dw.HERE / "shrink.py"}"' in msg and "UAC prompt" in msg
    assert f.ran == dw.PRUNES  # only the safe prunes ran: no shrink, no runner stop


def test_a_small_gap_is_not_worth_pausing_the_runners():
    msg = dw.message(22, low(35, 30)(), 2)
    assert "shrink.py" not in msg and "only shrinks when compacted" in msg


def test_unreadable_docker_file_is_named_and_gives_no_command(tmp_path):
    assert dw.docker_file(tmp_path / "missing.vhdx") is None
    msg = dw.message(12, {"Docker": 30 * GB, "temp folder": 3 * GB}, 2)
    assert "Not measured:" in msg and "Docker's disk file." in msg and "shrink.py" not in msg


def test_unreadable_docker_use_gives_no_command():
    assert "shrink.py" not in dw.message(12, {dw.DOCKER_FILE: 80 * GB}, 2)


def test_docker_file_reads_the_files_size(tmp_path):
    vhdx = tmp_path / "docker_data.vhdx"
    vhdx.write_bytes(b"x" * 1234)
    assert dw.docker_file(vhdx) == 1234


@pytest.mark.skipif(sys.platform == "win32", reason="truncate makes no sparse file on NTFS")
def test_a_sparse_docker_file_counts_only_what_it_takes_on_disk(tmp_path):
    vhdx = tmp_path / "docker_data.vhdx"
    with open(vhdx, "wb") as f:
        f.truncate(50 * 2**20)  # 50 MB long, nothing written: a compact would give nothing back
    assert dw.docker_file(vhdx) < 2**20


def test_default_path_reads_shrinks_vhdx(tmp_path, monkeypatch):
    vhdx = tmp_path / "docker_data.vhdx"
    vhdx.write_bytes(b"x" * 1234)
    monkeypatch.setitem(sys.modules, "shrink", types.SimpleNamespace(VHDX=vhdx))
    assert dw.docker_file() == 1234


def test_no_localappdata_leaves_docker_file_unmeasured(monkeypatch):
    monkeypatch.setitem(sys.modules, "shrink", types.SimpleNamespace(VHDX=None))
    assert dw.docker_file() is None


def test_missing_shrink_py_leaves_docker_file_unmeasured(monkeypatch):
    monkeypatch.setitem(sys.modules, "shrink", None)  # `import shrink` raises ImportError
    assert dw.docker_file() is None


def test_docker_and_its_disk_file_take_one_top_5_slot():
    sizes = {dw.DOCKER_FILE: 80 * GB, "Docker": 30 * GB, **{name: GB for name in dw.PLACES}}
    msg = dw.message(12, sizes, 2)
    listed = msg.split("Sizes: ")[1].split(" GB.")[0] + " GB"
    assert "Docker 30.0 GB" not in listed and "Docker's disk file 80.0 GB" in listed
    assert "Docker uses 30 GB" in msg  # still used for the compact line


def test_a_grower_outside_docker_is_named_biggest():
    msg = dw.message(12, {dw.DOCKER_FILE: 20 * GB, "Docker": 18 * GB, "Claude session logs": 40 * GB}, 2)
    assert "Biggest: Claude session logs" in msg and "shrink.py" not in msg


@pytest.mark.parametrize("word", ["downloads", "onedrive", "documents", "videos", "desktop", r"arvex\data",
                                  "wsl"])
def test_places_never_include_personal_folders_or_arvex_data(word):
    assert all(word not in path.lower() for path in dw.PLACES.values())

"""Nothing starts the runners while the Docker guard has them paused (#1648). Fake state files in tmp_path."""

import importlib.util
import json
import pathlib

import pytest

OFFICE = pathlib.Path(__file__).parents[1] / "scripts" / "office-pc"
spec = importlib.util.spec_from_file_location("runner_pause", OFFICE / "runner_pause.py")
rp = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rp)


def state(tmp_path, value):
    path = tmp_path / "docker_guard_state.json"
    path.write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")
    return path


@pytest.mark.parametrize("kind", ["disk", "plan", "guard"])
def test_each_pause_kind_keeps_the_runners_stopped_and_says_why(tmp_path, kind):
    logged = []
    path = state(tmp_path, {"paused_by": kind, "since": 1.0, "runners": ["DILSHAN-2", "DILSHAN-3"]})
    assert rp.runners_may_run(path, logged.append) == (False, f"docker guard paused ({kind})")
    assert logged == []


@pytest.mark.parametrize("kind", ["cleanup", 1, True, ["disk"], {"why": "disk"}])
def test_an_unknown_kind_of_pause_fails_safe(tmp_path, kind):
    may_run, why = rp.runners_may_run(state(tmp_path, {"paused_by": kind}), lambda m: None)
    assert may_run is False and why.startswith("docker guard paused (unknown kind")


def test_a_long_unknown_kind_is_cut_short_in_the_log_line(tmp_path):
    _, why = rp.runners_may_run(state(tmp_path, {"paused_by": "x" * 500}), lambda m: None)
    assert len(why) < 80


def test_a_missing_file_may_run_and_says_nothing(tmp_path):
    logged = []
    assert rp.runners_may_run(tmp_path / "none.json", logged.append) == (True, "") and logged == []


@pytest.mark.parametrize("value", [{}, {"paused_by": None}, {"paused_by": ""},
                                   {"first_dead": 5.0}, {"stop_failed": True, "first_dead": 5.0}])
def test_no_pause_in_the_file_may_run(tmp_path, value):
    """docker_guard writes these between pauses: `{}` after a resume, `first_dead` after one refused `docker info`."""
    logged = []
    assert rp.runners_may_run(state(tmp_path, value), logged.append) == (True, "") and logged == []


@pytest.mark.parametrize("text", ["", '{"paused_by": "di', "[1, 2]", "null", '"disk"', "\udcff"])
def test_an_unreadable_or_corrupt_file_may_run_with_one_warning(tmp_path, text):
    """A broken file can't stop the office for good."""
    path = tmp_path / "docker_guard_state.json"
    path.write_bytes(text.encode("utf-8", "surrogateescape"))
    logged = []
    assert rp.runners_may_run(path, logged.append) == (True, "")
    assert len(logged) == 1 and logged[0].startswith("WARNING docker guard state")


def test_only_the_bak_left_after_a_full_disk_still_keeps_the_runners_stopped(tmp_path):
    """#1647: the guard moved a broken file aside and could not save again, so only the `.bak` holds its pause."""
    (tmp_path / "docker_guard_state.json.bak").write_text(json.dumps({"paused_by": "disk"}), encoding="utf-8")
    logged = []
    path = tmp_path / "docker_guard_state.json"
    assert rp.runners_may_run(path, logged.append) == (False, "docker guard paused (disk)")
    assert len(logged) == 1 and logged[0].startswith("WARNING docker guard state")


def test_a_broken_file_is_left_for_the_guard_to_move_aside(tmp_path):
    path = state(tmp_path, '{"paused_by": "di')
    rp.runners_may_run(path, lambda m: None)
    assert [p.name for p in tmp_path.iterdir()] == ["docker_guard_state.json"]


@pytest.mark.parametrize("kind", [0, False, [], {}])
def test_a_falsy_kind_is_no_pause_as_in_backup_ps1(tmp_path, kind):
    assert rp.runners_may_run(state(tmp_path, {"paused_by": kind}), lambda m: None) == (True, "")


def test_a_folder_in_its_place_may_run_with_a_warning(tmp_path):
    path = tmp_path / "docker_guard_state.json"
    path.mkdir()
    logged = []
    assert rp.runners_may_run(path, logged.append) == (True, "") and len(logged) == 1


def test_it_reads_the_file_docker_guard_writes():
    spec = importlib.util.spec_from_file_location("docker_guard_for_pause", OFFICE / "docker_guard.py")
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    assert rp.DOCKER_STATE == guard.STATE


def test_the_guard_itself_never_asks_so_its_resume_still_starts_the_runners():
    assert "runner_pause" not in (OFFICE / "docker_guard.py").read_text(encoding="utf-8")

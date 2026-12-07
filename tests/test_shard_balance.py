"""Balancing the CI test parts by measured time (#2140): the timing output, the report, and a split that is the same
everywhere and only changes when the parts are more than a quarter apart."""

import json
import pathlib

import pytest

from scripts import shard_balance as sb
from tests import sharding

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_balanced_puts_the_longest_first_onto_the_lighter_part():
    times = {"tests/a.py": 50.0, "tests/b.py": 40.0, "tests/c.py": 30.0, "tests/d.py": 20.0, "tests/e.py": 20.0}
    plan = sharding.balanced(times, 2)
    assert plan == {"tests/a.py": 1, "tests/b.py": 2, "tests/c.py": 2, "tests/d.py": 1, "tests/e.py": 1}
    assert sb.totals(times, plan) == [90.0, 70.0]
    assert sharding.balanced(dict(reversed(list(times.items()))), 2) == plan  # input order doesn't matter


def test_files_the_timing_file_does_not_name_go_by_the_hash():
    plan = {"tests/a.py": 2}
    assert sharding.part_of("tests\\a.py", 2, plan) == 2
    assert sharding.part_of("tests/new.py", 2, plan) == sharding.shard_of("tests/new.py", 2)


def test_read_times_is_empty_for_a_missing_or_odd_file(tmp_path):
    assert sharding.read_times(tmp_path / "none.json") == {}
    odd = tmp_path / "odd.json"
    odd.write_text('{"files": ["x"]}', encoding="utf-8")
    assert sharding.read_times(odd) == {}
    good = tmp_path / "t.json"
    good.write_text('{"files": {"tests/a.py": 3, "tests/b.py": "x"}}', encoding="utf-8")
    assert sharding.read_times(good) == {"tests/a.py": 3.0}


def test_the_report_writes_only_when_the_parts_are_more_than_a_quarter_apart(monkeypatch):
    names = [f"tests/test_{i}.py" for i in range(40)]
    even = {name: 10.0 for name in names}
    lines, write = sb.report(even)
    assert not write and "no timing file" in lines[-1]
    heavy = dict(even)
    part_one = [n for n in names if sharding.shard_of(n, 2) == 1]
    heavy[part_one[0]] = 400.0  # one slow file makes the hash split lopsided
    lines, write = sb.report(heavy)
    assert write and "write tests/shard_times.json" in lines[-1]
    assert sb.uneven(sb.totals(heavy, sharding.balanced(heavy, 2))) < sb.UNEVEN


def test_load_adds_up_several_parts_and_windows_paths(tmp_path):
    one, two = tmp_path / "1.json", tmp_path / "2.json"
    one.write_text(json.dumps({"files": {"tests\\test_a.py": 2.0}}), encoding="utf-8")
    two.write_text(json.dumps({"files": {"tests/test_a.py": 1.5, "tests/test_b.py": 4.0}}), encoding="utf-8")
    assert sb.load([one, two]) == {"tests/test_a.py": 3.5, "tests/test_b.py": 4.0}


def test_write_only_with_the_flag_and_only_when_uneven(tmp_path, monkeypatch, capsys):
    target = tmp_path / "shard_times.json"
    monkeypatch.setattr(sb, "TIMES", target)
    monkeypatch.setattr(sb, "ROOT", tmp_path)
    times = tmp_path / "times.json"
    names = [f"tests/test_{i}.py" for i in range(40)]
    files = {name: 10.0 for name in names}
    files[[n for n in names if sharding.shard_of(n, 2) == 1][0]] = 400.0
    times.write_text(json.dumps({"files": files}), encoding="utf-8")
    assert sb.main([str(times)]) == 0 and not target.exists()
    assert sb.main([str(times), "--write"]) == 0 and json.loads(target.read_text(encoding="utf-8"))["parts"] == 2
    even = tmp_path / "even.json"
    even.write_text(json.dumps({"files": {n: 10.0 for n in names}}), encoding="utf-8")
    target.unlink()
    assert sb.main([str(even), "--write"]) == 0 and not target.exists()


def test_the_plugin_writes_times_and_reports_its_part(pytester_free_run):
    data, summary = pytester_free_run
    assert set(data) == {"shard", "files"} and data["shard"] == "1/2"
    assert summary.startswith("shard 1/2: ") and "files" in summary


def _fake_session(tmp_path):
    out = tmp_path / "times.json"
    options = {"--shard-times": str(out), "--shard": "1/2"}
    config = type("C", (), {"getoption": lambda self, name: options[name]})()
    return out, config


@pytest.fixture
def pytester_free_run(tmp_path, monkeypatch):
    """The plugin's hooks with fakes: no inner pytest run."""
    real = sharding._seconds
    monkeypatch.setattr(sharding, "_seconds", type(real)(float))
    for nodeid, seconds in (("tests/test_a.py::t1", 1.0), ("tests\\test_a.py::t2", 0.5), ("tests/test_b.py::t", 2.0)):
        sharding.pytest_runtest_logreport(type("R", (), {"nodeid": nodeid, "duration": seconds})())
    out, config = _fake_session(tmp_path)
    sharding.pytest_sessionfinish(type("S", (), {"config": config})(), pytest.ExitCode.OK)
    lines = []
    sharding.pytest_terminal_summary(type("T", (), {"write_line": lambda self, line: lines.append(line)})(), config)
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["files"] == {"tests/test_a.py": 1.5, "tests/test_b.py": 2.0}
    fake = sharding._seconds
    yield data, lines[0]
    for path, seconds in fake.items():  # this test's own setup and call went to the fake: keep them in the real total
        if path not in ("tests/test_a.py", "tests/test_b.py"):
            real[path] += seconds


def test_ci_runs_each_part_with_the_shard_plugin():
    """Each CI job runs `--shard "$SHARD"` (#2102), so the `shard k/N:` line from the plugin lands in its log."""
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert '--shard "$SHARD"' in ci and "SHARD: ${{ matrix.shard }}" in ci


def test_three_parts_are_judged_as_three(tmp_path, monkeypatch, capsys):
    names = [f"tests/test_{i}.py" for i in range(30)]
    timing = tmp_path / "t.json"
    timing.write_text(json.dumps({"files": {n: 10.0 for n in names}}), encoding="utf-8")
    monkeypatch.setattr(sb, "TIMES", tmp_path / "shard_times.json")
    monkeypatch.setattr(sb, "ROOT", tmp_path)
    assert sb.main([str(timing), "--parts", "3"]) == 0
    assert "part 3" in capsys.readouterr().out


def test_conftest_registers_every_hook_of_the_plugin():
    """pytest only calls the hooks named in conftest; a hook added to sharding.py and not imported there never runs."""
    from tests import conftest

    hooks = [name for name in vars(sharding) if name.startswith("pytest_")]
    assert hooks and [name for name in hooks if getattr(conftest, name, None) is not getattr(sharding, name)] == []


def test_a_real_run_writes_the_times_and_logs_its_part(tmp_path):
    """The hooks are registered through conftest, not called by hand: a real `--shard-times` run writes the file and
    prints the `shard k/N:` line."""
    import subprocess
    import sys

    part = sharding.shard_of("tests/test_sharding.py", 2)
    out = tmp_path / "times.json"
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts=",
                          "tests/test_sharding.py", "-k", "test_parse_shard", "--shard", f"{part}/2",
                          "--shard-times", str(out)], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stdout[-500:]
    assert f"shard {part}/2: " in run.stdout
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["shard"] == f"{part}/2" and list(data["files"]) == ["tests/test_sharding.py"]

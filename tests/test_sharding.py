"""Splitting the test run by file (#2088 part 2): stable, complete, and a typo never runs nothing."""

import pathlib

import pytest

from tests.sharding import parse_shard, shard_of

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_parse_shard():
    assert parse_shard("1/1") == (1, 1) and parse_shard("2/3") == (2, 3)
    for bad in ("0/2", "3/2", "two/3", "2", ""):
        with pytest.raises(pytest.UsageError):
            parse_shard(bad)


def test_every_test_file_lands_in_exactly_one_part_the_same_way_on_every_machine():
    files = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / "tests").rglob("test_*.py"))
    for n in (2, 3, 4):
        parts = {k: [f for f in files if shard_of(f, n) == k] for k in range(1, n + 1)}
        assert sorted(sum(parts.values(), [])) == files  # nothing lost, nothing twice
    two = [sum(shard_of(f, 2) == k for f in files) for k in (1, 2)]
    assert min(two) > len(files) // 4, f"CI's two parts are lopsided: {two} test files"
    assert shard_of("tests/test_notes.py", 3) == shard_of("tests\\test_notes.py", 3)  # Windows paths split the same


def test_the_ci_job_runs_each_part():
    ci = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    assert "SHARD: ${{ matrix.shard }}" in ci and ci.count('--shard "$SHARD"') == 2 and "CI_SHARDS" in ci
    assert "--shard ${{" not in ci  # never pasted into the shell script


def test_a_part_with_no_test_files_ends_green():
    """`--shard K/N` where no file lands in part K: exit 0, not pytest's "no tests ran" (5)."""
    import subprocess
    import sys

    other = 3 - shard_of("tests/test_sharding.py", 2)
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts=",
                          "tests/test_sharding.py", "--shard", f"{other}/2"], cwd=ROOT, capture_output=True, text=True,
                         timeout=120)
    assert run.returncode == 0, run.stdout[-500:]
    assert "deselected" in run.stdout


def test_a_run_that_collects_nothing_at_all_stays_red():
    """A wrong path or `testpaths` finds no tests: still exit 5 with `--shard`, so CI never goes green on zero tests."""
    import subprocess
    import sys

    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "addopts=",
                          "tests/sharding.py", "--shard", "1/2"], cwd=ROOT, capture_output=True, text=True,
                         timeout=120)
    assert run.returncode == pytest.ExitCode.NO_TESTS_COLLECTED, run.stdout[-500:]

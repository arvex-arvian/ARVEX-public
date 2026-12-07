"""The lock files (#1161) pin every package requirements*.txt asks for, inside its range, with hashes. No network."""

import re
import sys
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.version import Version

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import lock_requirements  # noqa: E402

PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==(\S+)")


def wanted(requirements: Path) -> list[Requirement]:
    lines = [line.split("#", 1)[0].strip() for line in requirements.read_text(encoding="utf-8").splitlines()]
    return [Requirement(line) for line in lines if line]


def pinned(lock: Path) -> dict[str, set[Version]]:
    """Package -> the versions the lock pins (more than one when they differ by Python version)."""
    pins: dict[str, set[Version]] = {}
    for line in lock.read_text(encoding="utf-8").splitlines():
        m = PIN.match(line)
        if m:
            pins.setdefault(m.group(1).lower().replace("_", "-"), set()).add(Version(m.group(2)))
    return pins


@pytest.mark.parametrize("requirements", lock_requirements.FILES)
def test_every_wanted_package_is_pinned_inside_its_range_with_hashes(requirements):
    lock = lock_requirements.lock_path(requirements)
    assert lock.exists(), f"{lock.name} is missing: run `{lock_requirements.COMMAND}`"
    pins = pinned(lock)
    for req in wanted(ROOT / requirements):
        name = req.name.lower().replace("_", "-")
        assert name in pins, f"{name} is in {requirements} but not in {lock.name}: run `{lock_requirements.COMMAND}`"
        for version in pins[name]:
            assert req.specifier.contains(version, prereleases=False), \
                f"{lock.name} pins {name}=={version}, outside {requirements}'s {req.specifier or 'any version'}"
    text = lock.read_text(encoding="utf-8")
    assert "--hash=sha256:" in text and text.count("--hash=sha256:") >= len(pins)
    assert "requirements_lock" not in text  # never a lock of the wrong file
    assert f"Lock file for {requirements}" in text.splitlines()[0]


def test_lock_names_follow_the_requirements_files():
    assert lock_requirements.lock_path("requirements.txt") == ROOT / "requirements.lock"
    assert lock_requirements.lock_path("requirements-dev.txt") == ROOT / "requirements-dev.lock"


def pip_audit_runs(workflow: str) -> list[str]:
    """Each pip-audit command in a workflow, with its backslash-continued lines joined."""
    joined = re.sub(r"\s*\\\n\s*", " ", workflow)
    return [line.strip() for line in joined.splitlines() if re.match(r"\s*(- )?(run: )?pip-audit\s", line)]


def test_security_audits_each_lock_file_in_its_own_run():
    # #1299: given both locks, pip-audit died on "package pillow has duplicate requirements" and audited nothing.
    workflow = (ROOT / ".github" / "workflows" / "security.yml").read_text(encoding="utf-8")
    locks_per_run = [re.findall(r"\S+\.lock\b", run) for run in pip_audit_runs(workflow)]
    assert not [locks for locks in locks_per_run if len(locks) > 1], "one lock file per pip-audit run"
    audited = sorted(lock for locks in locks_per_run for lock in locks)
    assert audited == sorted(lock_requirements.lock_path(f).name for f in lock_requirements.FILES)


def test_a_pip_audit_command_split_over_lines_counts_as_one_run():
    workflow = "        run: |\n          pip-audit --disable-pip \\\n            -r a.lock -r b.lock\n"
    assert pip_audit_runs(workflow) == ["pip-audit --disable-pip -r a.lock -r b.lock"]


def test_both_locks_pin_pillow_13_wherever_python_allows_it():
    # #1299: the dev lock stayed on 12.3.0 for every Python, with CVEs fixed in 13.0.0 (which needs Python 3.11+).
    for requirements in ("requirements.txt", "requirements-dev.txt"):  # the optional locks pull in no pillow
        lines = lock_requirements.lock_path(requirements).read_text(encoding="utf-8").splitlines()
        assert [line for line in lines if line.startswith("pillow==")] == [
            "pillow==12.3.0 ; python_full_version < '3.11' \\",
            "pillow==13.0.0 ; python_full_version >= '3.11' \\",
        ], requirements


def test_the_tv_lock_never_moves_a_package_arvex_itself_pins():
    """requirements-googletv.lock goes into ARVEX's own venv but is resolved on its own (#2138): every package both
    locks pin must have the same versions, or installing the TV lock would silently move one of ARVEX's audited pins."""
    main, tv = pinned(ROOT / "requirements.lock"), pinned(ROOT / "requirements-googletv.lock")
    moved = {name: (sorted(map(str, main[name])), sorted(map(str, tv[name])))
             for name in main.keys() & tv.keys() if main[name] != tv[name]}
    assert not moved, f"re-lock requirements-googletv.txt against requirements.lock's versions: {moved}"


def test_there_is_one_google_tv_requirements_file():
    # #2138: the round-1 requirements-tv.txt and #1015's requirements-googletv.txt both existed; only the one
    # _tv_google.py names is locked and audited.
    assert not (ROOT / "requirements-tv.txt").exists() and not (ROOT / "requirements-tv.lock").exists()
    assert "requirements-googletv.txt" in lock_requirements.FILES

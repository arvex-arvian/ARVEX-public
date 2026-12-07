"""The two Apify Actors' own test suites (#1073) run in normal CI, each in a pytest process of its own.

Both Actors have a `src` package and a `tests` package, so they can't share one pytest process with each other or
with ARVEX's tests: `from src import main` would find whichever was imported first. Each suite needs the Actor SDK,
httpx and cryptography (in requirements-dev.txt) and makes no network calls. No `APIFY_*` variable reaches them, so
a real token on this PC is never used by a test run.

A Python without those packages (a PC set up from requirements.txt only) skips a suite and names what is missing. On
26 Nov the ssl-uptime-checker suite failed on Windows that way: that Python had no httpx (#2068), which the Actor's
checker imports, so its child pytest failed at import. It was not slow (#2067).
"""

import importlib.util
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "dilshans-requests" / "earning" / "round-2" / "apify"
ACTORS = {"ssl-uptime-checker": 29, "dockerfile-best-practice-checker": 32}  # at least 61 together, as the ticket says
TIMEOUT = 600  # seconds for one suite; the Actor SDK's local runs take a few seconds each
NEEDS = ("apify", "httpx", "cryptography")  # what the Actors and their tests import, from requirements-dev.txt


def missing(packages=NEEDS) -> list[str]:
    """The packages the child pytest, run with this same Python, could not import."""
    return [name for name in packages if importlib.util.find_spec(name) is None]


def test_missing_names_each_package_not_installed():
    assert missing(("os", "no_such_package_2067", "json", "nor_this_one_2067")) == [
        "no_such_package_2067", "nor_this_one_2067"]


def test_a_python_without_httpx_skips_the_suite_and_says_why(tmp_path, monkeypatch):
    # every other package counts as installed, so the message is the same on a PC with or without the dev lock
    monkeypatch.setattr(importlib.util, "find_spec", lambda name, *a: None if name == "httpx" else object())
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("the child pytest must not start"))
    with pytest.raises(pytest.skip.Exception, match=r"^httpx not installed: pip install .*requirements-dev\.lock"):
        test_actor_suite_passes(tmp_path, "ssl-uptime-checker", ACTORS["ssl-uptime-checker"])


@pytest.mark.parametrize("actor, expected", sorted(ACTORS.items()))
def test_actor_suite_passes(tmp_path, actor, expected):
    folder = KIT / actor
    if actor == "dockerfile-best-practice-checker" and sys.platform == "win32":
        pytest.skip("this suite runs the Actor in a forked child, which Windows has no fork for")
    if lacking := missing():
        pytest.skip(f"{', '.join(lacking)} not installed: pip install --require-hashes -r requirements-dev.lock")
    ini = tmp_path / "pytest.ini"  # its own config: ARVEX's pyproject (testpaths, asyncio mode) stays out of it
    ini.write_text("[pytest]\n", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("APIFY_")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    started = time.perf_counter()
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-c", str(ini), "--rootdir", str(folder),
         str(folder / "tests")],
        cwd=folder, env=env, capture_output=True, text=True, timeout=TIMEOUT)
    took = time.perf_counter() - started
    tail = f"{actor} suite exited {done.returncode} after {took:.1f} s\n" + done.stdout[-3000:] + done.stderr[-1500:]
    assert done.returncode == 0, tail
    found = re.search(r"(\d+) passed", done.stdout)
    assert found is not None and int(found.group(1)) >= expected, tail

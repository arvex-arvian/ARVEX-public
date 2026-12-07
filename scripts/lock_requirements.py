"""Pin every package to one exact version with hashes (#1161), so the audit, CI and your PC install the same thing.

`requirements.txt` and `requirements-dev.txt` say what ARVEX wants (ranges such as `anthropic>=2.3,<3`).
This script turns each into a lock file next to it (`requirements.lock`, `requirements-dev.lock`): every
package and everything it pulls in, at one exact version, with SHA-256 hashes, for Windows, Linux and macOS
and Python 3.10 to 3.13 in one file. `scripts/setup.ps1`, CI and the weekly security scan install from the
lock files, so a new release of some package can't change a build until this script is run again.

    python scripts/lock_requirements.py          # refresh both lock files (needs internet)
    python scripts/lock_requirements.py --check  # exit 1 if a lock file is missing or out of date

Run it after changing a requirements*.txt file, or to pick up newer versions, and commit the .lock files.
It uses uv (https://docs.astral.sh/uv/) and installs it with pip if it is missing. Plain script, no AI.
`requirements-own-voice.txt` is not locked: setup-own-voice.bat installs it in a special order with --no-deps.
The optional `requirements-train.txt` and `requirements-googletv.txt` are locked the same way (#2138), so their
packages are pinned with hashes too; neither is installed with ARVEX itself.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ("requirements.txt", "requirements-dev.txt",
         "requirements-train.txt",  # optional: training the persona model (#38)
         "requirements-googletv.txt")  # optional: the Google TV Streamer (#1015)
PYTHON_FLOOR = "3.10"  # pyproject.toml requires-python
COMMAND = "python scripts/lock_requirements.py"  # written into the lock file's header instead of uv's own line


def lock_path(requirements: str) -> Path:
    return ROOT / requirements.replace(".txt", ".lock")


def uv_command() -> list[str]:
    """uv on PATH, or the uv module of this Python (installed if needed)."""
    if shutil.which("uv"):
        return ["uv"]
    try:
        import uv  # noqa: F401
    except ImportError:
        print("Installing uv...", flush=True)
        subprocess.run([sys.executable, "-m", "pip", "install", "--quiet", "uv"], check=True)
    return [sys.executable, "-m", "uv"]


def compile_lock(uv: list[str], requirements: str, out: Path) -> None:
    subprocess.run([*uv, "pip", "compile", requirements, "--universal", "--python-version", PYTHON_FLOOR,
                    "--generate-hashes", "--no-header", "--quiet", "-o", str(out)], cwd=ROOT, check=True)
    header = (f"# Lock file for {requirements}: one exact version of every package, with hashes, for Windows,\n"
              f"# Linux and macOS on Python {PYTHON_FLOOR}+. Made by `{COMMAND}`; edit {requirements} instead.\n")
    out.write_text(header + out.read_text(encoding="utf-8"), encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="only say whether the lock files are up to date")
    args = parser.parse_args(argv)
    uv = uv_command()
    stale = []
    for requirements in FILES:
        out = lock_path(requirements)
        if args.check:
            fresh = out.with_suffix(".lock.check")
            try:
                compile_lock(uv, requirements, fresh)
                same = out.exists() and out.read_text(encoding="utf-8") == fresh.read_text(encoding="utf-8")
            finally:
                fresh.unlink(missing_ok=True)
            print(f"{out.name}: {'up to date' if same else 'OUT OF DATE'}")
            if not same:
                stale.append(out.name)
        else:
            compile_lock(uv, requirements, out)
            lines = out.read_text(encoding="utf-8").splitlines()
            pins = sum(1 for line in lines if "==" in line and not line.startswith("#"))
            print(f"{out.name}: {pins} packages pinned")
    if stale:
        print(f"Run `{COMMAND}` and commit the result.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

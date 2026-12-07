"""Build `docs/office-runbook.md` from the fragments in `docs/office-runbook.d/`.

A new runbook section or incident is one new small file instead of an edit to the shared page, so open
PRs stop clashing on it (#1635, see docs/office-runbook.d/README.md). Sections are
`docs/office-runbook.d/NNN-<topic>.md`, incidents `docs/office-runbook.d/incidents/NNN-<YYYY-MM-DD>-<slug>.md`.
They are joined as they are, in file name order, with the incidents right after `090-incidents.md`.
Plain script, no AI.

    python scripts/build_runbook.py           # rewrite docs/office-runbook.md
    python scripts/build_runbook.py --check   # exit 1 when docs/office-runbook.md is out of date
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRAGMENTS = "docs/office-runbook.d"
INCIDENTS = "incidents"
INCIDENTS_AFTER = "090-incidents.md"
TARGET = "docs/office-runbook.md"
SECTION_NAME = re.compile(r"^\d{3}-[a-z0-9-]+\.md$")
INCIDENT_NAME = re.compile(r"^\d{3}-\d{4}-\d{2}-\d{2}-[a-z0-9-]+\.md$")
NOTE = (
    b"<!-- Built by scripts/build_runbook.py from docs/office-runbook.d/. "
    b"Edit the fragments there, then run the script; never edit this file by hand. -->\n\n"
)


class FragmentError(Exception):
    pass


def _read(path: Path, shown: str) -> bytes:
    data = path.read_bytes()
    if b"\r" in data:
        raise FragmentError(f"{shown}: use LF line ends, not CRLF")
    if not data.endswith(b"\n"):
        raise FragmentError(f"{shown}: must end with a newline")
    return data


def _incidents(folder: Path) -> list[bytes]:
    if not folder.is_dir():
        raise FragmentError(f"{FRAGMENTS}/{INCIDENTS}/ is missing")
    out = []
    for path in sorted(folder.iterdir()):
        shown = f"{FRAGMENTS}/{INCIDENTS}/{path.name}"
        if not path.is_file() or not INCIDENT_NAME.match(path.name):
            raise FragmentError(f"{shown}: unexpected file, name must look like 200-2026-11-18-what-happened.md")
        out.append(_read(path, shown))
    return out


def build(root: Path | None = None) -> bytes:
    """The built text of the runbook, from the fragments under `root`."""
    root = root or ROOT
    folder = root / FRAGMENTS
    parts = [NOTE]
    placed = False
    for path in sorted(folder.iterdir()):
        if path.name in ("README.md", INCIDENTS):
            continue
        shown = f"{FRAGMENTS}/{path.name}"
        if not path.is_file() or not SECTION_NAME.match(path.name):
            raise FragmentError(f"{shown}: unexpected file, name must look like 010-topic.md")
        parts.append(_read(path, shown))
        if path.name == INCIDENTS_AFTER:
            parts.extend(_incidents(folder / INCIDENTS))
            placed = True
    if not placed:
        raise FragmentError(f"{FRAGMENTS}/{INCIDENTS_AFTER} is missing: the incidents go after it")
    return b"".join(parts)


def stale(root: Path | None = None, built: bytes | None = None) -> bool:
    """True when the runbook differs from what the fragments build (missing counts as different)."""
    root = root or ROOT
    path = root / TARGET
    return not path.is_file() or path.read_bytes() != (build(root) if built is None else built)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if the runbook is out of date")
    args = parser.parse_args(argv)
    try:
        built = build()
    except FragmentError as exc:
        print(f"build_runbook: {exc}", file=sys.stderr)
        return 1
    if args.check:
        if stale(ROOT, built):
            print(f"{TARGET} is out of date: run python scripts/build_runbook.py", file=sys.stderr)
            return 1
        return 0
    (ROOT / TARGET).write_bytes(built)
    print(f"wrote {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

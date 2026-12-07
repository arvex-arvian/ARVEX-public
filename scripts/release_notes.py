"""Release notes: the version on main and its changelog entry.

Run by .github/workflows/publish-release.yml. It prints the version from
pyproject.toml and writes that version's section of CHANGELOG.md to a file, which
becomes the GitHub release's notes. No AI involved.

    python scripts/release_notes.py --notes notes.md   # prints e.g. 0.0.1

Exits with 2 when the changelog has no entry for the version yet.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

VERSION = re.compile(r'^version\s*=\s*"(\d+\.\d+\.\d+)"', re.MULTILINE)
HEADING = re.compile(r"^## ")
ENTRY = re.compile(r"^## \[(\d+\.\d+\.\d+)\]")
NO_ENTRY = 2  # exit code: nothing to publish yet


def read_version(pyproject: str) -> str:
    """The project version, for example "0.0.1"."""
    match = VERSION.search(pyproject)
    if not match:
        raise ValueError("pyproject.toml has no version = \"X.Y.Z\" line")
    return match.group(1)


def changelog_section(changelog: str, version: str) -> str:
    """The body of the "## [version]" entry, without its heading, or "" if missing."""
    lines: list[str] = []
    found = False
    for line in changelog.splitlines():
        if HEADING.match(line):
            if found:
                break
            entry = ENTRY.match(line)
            found = bool(entry) and entry.group(1) == version
            continue
        if found:
            lines.append(line)
    return "\n".join(lines).strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", type=Path, default=Path("."))
    parser.add_argument("--notes", type=Path, required=True, help="where to write the release notes")
    args = parser.parse_args(argv)

    version = read_version((args.root / "pyproject.toml").read_text(encoding="utf-8"))
    changelog = args.root / "CHANGELOG.md"
    notes = changelog_section(changelog.read_text(encoding="utf-8"), version) if changelog.exists() else ""
    if not notes:
        print(f"CHANGELOG.md has no entry for {version}", file=sys.stderr)
        return NO_ENTRY
    args.notes.write_text(notes + "\n", encoding="utf-8")
    print(version)
    return 0


if __name__ == "__main__":
    sys.exit(main())

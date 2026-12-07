"""Build `.env.example` and `docs/CONFIGURATION.md` from the fragments in `config.d/`.

A new setting adds lines to one small fragment instead of editing the two shared files, so open PRs
stop clashing on them (see config.d/README.md). Fragments are `config.d/NNN-<feature>.env` (lines of
`.env.example`) and `config.d/NNN-<feature>.md` (a part of CONFIGURATION.md). They are joined as they
are, in file name order: the three-digit number sets the order. Plain script, no AI.

    python scripts/build_config.py           # rewrite .env.example and docs/CONFIGURATION.md
    python scripts/build_config.py --check   # exit 1 when either built file is out of date
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRAGMENTS = "config.d"
FRAGMENT_NAME = re.compile(r"^\d{3}-[a-z0-9-]+\.(env|md)$")
TARGETS = {"env": ".env.example", "md": "docs/CONFIGURATION.md"}


class FragmentError(Exception):
    pass


def build(root: Path | None = None) -> dict[str, bytes]:
    """The built text of each target file (by its path under `root`), from the fragments."""
    root = root or ROOT
    folder = root / FRAGMENTS
    parts: dict[str, list[bytes]] = {"env": [], "md": []}
    for path in sorted(folder.iterdir()):
        if path.name == "README.md":
            continue
        match = FRAGMENT_NAME.match(path.name)
        if not match:
            raise FragmentError(f"{FRAGMENTS}/{path.name}: name must look like 010-feature.env or 010-feature.md")
        data = path.read_bytes()
        if b"\r" in data:
            raise FragmentError(f"{FRAGMENTS}/{path.name}: use LF line ends, not CRLF")
        if not data.endswith(b"\n"):
            raise FragmentError(f"{FRAGMENTS}/{path.name}: must end with a newline")
        parts[match.group(1)].append(data)
    return {TARGETS[kind]: b"".join(chunks) for kind, chunks in parts.items()}


def stale(root: Path | None = None) -> list[str]:
    """The built files that differ from what the fragments build (missing counts as different)."""
    root = root or ROOT
    out = []
    for name, wanted in build(root).items():
        path = root / name
        if not path.is_file() or path.read_bytes() != wanted:
            out.append(name)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if a built file is out of date")
    args = parser.parse_args(argv)
    try:
        built = build()
    except FragmentError as exc:
        print(f"build_config: {exc}", file=sys.stderr)
        return 1
    if args.check:
        old = stale()
        for name in old:
            print(f"{name} is out of date: run python scripts/build_config.py", file=sys.stderr)
        return 1 if old else 0
    for name, data in built.items():
        (ROOT / name).write_bytes(data)
        print(f"wrote {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

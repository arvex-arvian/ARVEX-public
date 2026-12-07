"""Build `docs/VOICE_COMMANDS.md` from the fragments in `docs/voice-commands.d/` (#1628).

A new voice command adds one small file instead of editing the shared page, so open PRs stop clashing
on it (see docs/voice-commands.d/README.md). The layout:

    _intro.md             the title and the lines before the first section
    _order.txt            section folders in page order
    <section>/_head.md    the "## " heading, its prose and the table header
    <section>/<cmd>.md    one table row (or the few rows of one command), or a "### " part
    <section>/_tail.md    closing prose, if the section has any
    <section>/_order.txt  the files in page order (names without .md)

Anything not in an `_order.txt` comes after the listed ones, alphabetically: an unlisted row file
at the end of the section's table, any other file at the end of the section. Fragments are joined as
they are, so a row file holds only `|` rows (no blank lines) and the blank line after a table starts the
file that follows it. Plain script, no AI.

    python scripts/build_voice_commands.py           # rewrite docs/VOICE_COMMANDS.md
    python scripts/build_voice_commands.py --check   # exit 1 when it is out of date
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FRAGMENTS = "docs/voice-commands.d"
TARGET = "docs/VOICE_COMMANDS.md"
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
REBUILD = "run python scripts/build_voice_commands.py and commit the result"


class FragmentError(Exception):
    pass


def read(path: Path, root: Path) -> str:
    where = path.relative_to(root).as_posix()
    data = path.read_bytes()
    if b"\r" in data:
        raise FragmentError(f"{where}: use LF line ends, not CRLF")
    if not data.endswith(b"\n"):
        raise FragmentError(f"{where}: must end with a newline")
    return data.decode("utf-8")


def is_rows(text: str) -> bool:
    return text.startswith("|")


def ordered(names: list[str], order_file: Path, is_row: dict[str, bool]) -> list[str]:
    """`names` in `_order.txt` order; unlisted rows go after the last row, other unlisted names last."""
    listed = order_file.read_text(encoding="utf-8").split() if order_file.is_file() else []
    out = [n for n in dict.fromkeys(listed) if n in names]
    rest = sorted(n for n in names if n not in out)
    rows = [n for n in rest if is_row.get(n)]
    last_row = max((i for i, n in enumerate(out) if is_row.get(n)), default=len(out) - 1)
    out[last_row + 1:last_row + 1] = rows
    return out + [n for n in rest if not is_row.get(n)]


def section(folder: Path, root: Path) -> list[str]:
    """The fragments of one section folder, in page order."""
    texts: dict[str, str] = {}
    for path in folder.iterdir():
        if path.name == "_order.txt":
            continue
        stem = path.stem
        if path.suffix != ".md" or not (stem in ("_head", "_tail") or NAME.match(stem)):
            raise FragmentError(f"{path.relative_to(root).as_posix()}: name must be kebab-case, like stop-the-timer.md")
        text = read(path, root)
        if is_rows(text) and any(not line.startswith("|") for line in text.splitlines()):
            raise FragmentError(f"{path.relative_to(root).as_posix()}: a table row file holds only '|' rows, "
                                "no blank lines, so the table isn't broken")
        texts[stem] = text
    middle = [n for n in texts if n not in ("_head", "_tail")]
    names = ordered(middle, folder / "_order.txt", {n: is_rows(texts[n]) for n in middle})
    return [texts[n] for n in ["_head", *names, "_tail"] if n in texts]


def build(root: Path | None = None) -> str:
    """The text of docs/VOICE_COMMANDS.md built from the fragments."""
    root = root or ROOT
    base = root / FRAGMENTS
    folders = [p.name for p in base.iterdir() if p.is_dir()]
    for name in folders:
        if not NAME.match(name):
            raise FragmentError(f"{FRAGMENTS}/{name}: folder name must be kebab-case, like stopping-arvex")
    pieces = [read(base / "_intro.md", root)]
    for name in ordered(folders, base / "_order.txt", {}):
        pieces += section(base / name, root)
    return "".join(pieces)


def stale(root: Path | None = None) -> bool:
    """True when the committed page differs from what the fragments build (missing counts)."""
    root = root or ROOT
    wanted = build(root).encode("utf-8")
    path = root / TARGET
    return not path.is_file() or path.read_bytes() != wanted


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if the built page is out of date")
    args = parser.parse_args(argv)
    try:
        if args.check:
            if stale():
                print(f"{TARGET} is out of date: {REBUILD}", file=sys.stderr)
                return 1
            return 0
        (ROOT / TARGET).write_bytes(build().encode("utf-8"))
    except FragmentError as exc:
        print(f"build_voice_commands: {exc}", file=sys.stderr)
        return 1
    print(f"wrote {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

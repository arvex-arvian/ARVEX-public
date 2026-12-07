"""Set a value in ARVEX's .env file, for the setup scripts (#216): `python -m arvex.envfile KEY VALUE`.

The line `KEY=...` is replaced where it is (also a commented-out `# KEY=`), or added at the end. Every other line,
comment and blank line stays exactly as it was. Values with spaces, quotes or line breaks are refused, so a
script can never write something that breaks the file.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from .config import PROJECT_ROOT

_KEY = re.compile(r"^[A-Z][A-Z0-9_]*$")
_VALUE = re.compile(r"^[A-Za-z0-9._:/@+-]*$")


def set_value(path: Path, key: str, value: str) -> bool:
    """Write KEY=value into the file at `path`. True if the file changed."""
    if not _KEY.match(key):
        raise ValueError(f"not a setting name: {key!r}")
    if not _VALUE.match(value):
        raise ValueError("the value may only hold letters, digits and . _ : / @ + -")
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        text = ""
    lines = text.splitlines()
    wanted = f"{key}={value}"
    pattern = re.compile(rf"^\s*(?:#\s*)?{re.escape(key)}\s*=")
    for i, line in enumerate(lines):
        if pattern.match(line):
            if line == wanted:
                return False
            lines[i] = wanted
            break
    else:
        lines.append(wanted)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return True


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        print("Use: python -m arvex.envfile KEY VALUE")
        return 2
    try:
        changed = set_value(PROJECT_ROOT / ".env", args[0], args[1])
    except (ValueError, OSError) as exc:
        print(f"Couldn't change .env: {exc}")
        return 1
    print(f"{args[0]} is {'now' if changed else 'already'} set in .env.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

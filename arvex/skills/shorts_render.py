"""The Shorts skill's markdown, folder and small file helpers, moved out of `shorts.py` (#1745); `shorts.py` imports
them back."""

from __future__ import annotations

import os
import re
from datetime import date
from pathlib import Path

from .shorts_patterns import _NUMBER_WORDS
from .shorts_said import SAID_FLAG_MANY, SAID_FLAG_ONE, SAID_NO_FLAGS
from .shorts_script import Script


def render_markdown(script: Script, notes: list[str]) -> str:
    lines = [f"# Short: {script.topic}" + (f" ({script.template} style)" if script.template else ""), "",
             "## Hook", script.hook, "", "## Point", *script.point, "",
             "## End line", script.end_line, "", "## Question comment", script.question or "None.", "",
             "## Shot list"]
    lines += [f"{i}. {shot}" for i, shot in enumerate(script.shots, 1)] or ["None."]
    if script.ranking:
        lines += ["", "## Ranking", " / ".join(script.ranking.title)]
        lines += [f"- #{i.rank} {i.name}: {i.reason}" for i in script.ranking.items]
    lines += ["", "## Sources", "_From the model's memory and not checked. Open each link before you post._"]
    lines += [f"- {f.claim}: {f.url}" for f in script.sourced()] or ["None."]
    lines += ["", "## Unsourced facts"]
    lines += [f"- {f.claim}" for f in script.unsourced()] or ["None."]
    if notes:
        lines += ["", "## Notes", *[f"- {n}" for n in notes]]
    return "\n".join(lines) + "\n"


def slugify(topic: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:50].strip("-")
    return slug or "short"


def new_folder(root: Path, day: date, slug: str) -> Path:
    """A fresh `<day>-<slug>` folder under `root`, or `-2`, `-3` ... if that name is taken. Never reuses one."""
    root.mkdir(parents=True, exist_ok=True)
    base = f"{day.isoformat()}-{slug}"
    for n in range(1, 1000):
        folder = root / (base if n == 1 else f"{base}-{n}")
        try:
            folder.mkdir(exist_ok=False)
        except FileExistsError:
            continue
        if not folder.resolve().is_relative_to(root.resolve()):
            raise OSError("folder outside the shorts folder")
        return folder
    raise OSError("too many scripts with this name")


def _seconds(words: int) -> int:
    return int(words / 2.5 / 5 + 0.5) * 5


def _flag_line(script: Script) -> str:
    count = len(script.unsourced())
    if count == 1:
        return SAID_FLAG_ONE
    if count:
        return SAID_FLAG_MANY.format(count=_NUMBER_WORDS[count] if count < len(_NUMBER_WORDS) else count)
    return SAID_NO_FLAGS if script.sourced() else ""


def _write_atomic(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)

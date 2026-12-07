"""Adds the Remote Control timing hooks to `.claude/settings.local.json` in the ARVEX folder (#1121, #1835).

Run by scripts/install-rc-keepwarm.ps1 with the venv's pythonw and the hook script's path. Two hooks, both
scripts/rc_timing_hook.py: `UserPromptSubmit` (a prompt was taken) and `Stop` with `--event done` (a reply finished).
Keep-warm reads their time lines to tell an idle session from a busy one. An existing file is merged: only an event
that has no rc_timing_hook.py entry yet gets one, everything else is kept as it was, and the old file is copied to
`.bak` first. Running it twice changes nothing. A file that isn't a JSON object is left alone, and it says what to add.

    python scripts/rc_hook_settings.py <settings.local.json> <pythonw.exe> <rc_timing_hook.py>
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arvex.watch.office_state import save_atomic  # noqa: E402

MARKER = "rc_timing_hook.py"
TIMEOUT = 5


def commands(pythonw: str, hook: str) -> dict[str, str]:
    """The command for each event. The UserPromptSubmit one is the same as #1121's, so an old install matches it."""
    base = f'"{pythonw}" "{hook}"'
    return {"UserPromptSubmit": base, "Stop": f"{base} --event done"}


def _ours(group: Any) -> bool:
    hooks = group.get("hooks") if isinstance(group, dict) else None
    return isinstance(hooks, list) and any(isinstance(h, dict) and MARKER in str(h.get("command", "")) for h in hooks)


def merge(settings: Any, wanted: dict[str, str]) -> tuple[dict[str, Any], list[str]]:
    """The settings with our hooks added where missing, and the events added. Raises ValueError for a shape it
    can't merge into safely (not an object, or `hooks` / an event list of the wrong type)."""
    if not isinstance(settings, dict):
        raise ValueError("the file isn't a JSON object")
    merged = dict(settings)
    hooks = merged.get("hooks", {})
    if not isinstance(hooks, dict):
        raise ValueError('"hooks" isn\'t an object')
    hooks = dict(hooks)
    added = []
    for event, command in wanted.items():
        groups = hooks.get(event, [])
        if not isinstance(groups, list):
            raise ValueError(f'"hooks.{event}" isn\'t a list')
        if not any(_ours(group) for group in groups):
            hooks[event] = [*groups, {"hooks": [{"type": "command", "command": command, "timeout": TIMEOUT}]}]
            added.append(event)
    merged["hooks"] = hooks
    return merged, added


def installed(path: Path) -> bool:
    """Whether both timing hooks are in the settings file, the Stop one with `--event done`. Without them the log
    can't show a reply being written, so keep-warm never refreshes a session (it could end one mid-reply)."""
    try:
        hooks = json.loads(path.read_text(encoding="utf-8-sig")).get("hooks")
    except (OSError, ValueError, AttributeError):
        return False
    if not isinstance(hooks, dict):
        return False

    def has(event: str, text: str) -> bool:
        groups = hooks.get(event)
        return isinstance(groups, list) and any(
            _ours(g) and any(text in str(h.get("command", "")) for h in g["hooks"] if isinstance(h, dict))
            for g in groups)

    return has("UserPromptSubmit", MARKER) and has("Stop", "--event done")


def install(path: Path, pythonw: str, hook: str) -> str:
    """Merge into `path` and say what happened. Raises OSError when it can't read or write the file."""
    wanted = commands(pythonw, hook)
    settings: Any = {}
    if path.exists():
        try:
            settings = json.loads(path.read_text(encoding="utf-8-sig"))
        except ValueError:
            return f"Not changed: {path} isn't valid JSON. Add these hooks by hand: " + "; ".join(
                f"{event}: {command}" for event, command in wanted.items())
    try:
        merged, added = merge(settings, wanted)
    except ValueError as exc:
        return f"Not changed: {path}: {exc}. Add these hooks by hand: " + "; ".join(
            f"{event}: {command}" for event, command in wanted.items())
    if not added:
        return f"Not changed: {path} already has the timing hooks."
    if path.exists():
        shutil.copyfile(path, path.with_name(path.name + ".bak"))
    save_atomic(path, json.dumps(merged, indent=2) + "\n")
    return (f"Added the {' and '.join(added)} timing hook{'s' if len(added) > 1 else ''} to {path} "
            "(they log a time to data\\rc_timing.log, never the prompt).")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 3:
        print(__doc__.strip().splitlines()[-1].strip())
        return 2
    try:
        print(install(Path(args[0]), args[1], args[2]))
    except OSError as exc:
        print(f"Couldn't update {args[0]}: {type(exc).__name__}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

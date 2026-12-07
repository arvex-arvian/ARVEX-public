"""Is the persona training set (#37) ready to train on (#38)? Counts and problems, no training packages.

Shared by `scripts/train_persona.py --check` and the voice skill `arvex/skills/persona_training.py`, so both read
the set by the same rule. Blocking file reads: from async code, run `check_set` with `asyncio.to_thread`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .training_files import EVAL_FILE, TRAIN_FILE

OUT_NAME = "arvex-persona"
MIN_EXAMPLES = 200  # fewer and the model only memorises a handful of chats


@dataclass
class Check:
    train: int
    evals: int
    problems: list[str]
    missing: bool = False  # a file of the set isn't there
    damaged: bool = False  # a record isn't a system/user/assistant chat

    @property
    def ok(self) -> bool:
        return not self.problems


def check_set(folder: Path) -> Check:
    """Counts and problems with the training set: present, chat-shaped, big enough, no stray roles.

    Raises OSError or UnicodeDecodeError if a file is there but can't be read."""
    problems, counts, missing, damaged = [], {}, False, False
    for name in (TRAIN_FILE, EVAL_FILE):
        path = folder / name
        if not path.is_file():
            problems.append(f"{name} is missing: run python -m arvex.training_set first")
            counts[name], missing = 0, True
            continue
        rows = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        counts[name] = len(rows)
        for number, line in enumerate(rows, start=1):
            try:
                roles = [m["role"] for m in json.loads(line)["messages"]]
            except (ValueError, KeyError, TypeError):
                problems.append(f"{name} line {number} is not a chat record")
                damaged = True
                break
            if roles != ["system", "user", "assistant"]:
                problems.append(f"{name} line {number} has roles {roles}")
                damaged = True
                break
    if (folder / TRAIN_FILE).is_file() and counts[TRAIN_FILE] < MIN_EXAMPLES:
        problems.append(f"only {counts[TRAIN_FILE]} training chats; at least {MIN_EXAMPLES} are needed (keep the "
                        "daily log on for a few more weeks)")
    return Check(counts.get(TRAIN_FILE, 0), counts.get(EVAL_FILE, 0), problems, missing, damaged)

"""What the run_command skill says: the read-back, the spoken summary and the command's name. Split from
run_command.py (#1748)."""

from __future__ import annotations

import re
from pathlib import Path

from ..jobs import FAILED, FINISHED, TIMED_OUT, Job
from ..memory import looks_secret
from ..text import clean_for_speech
from ._run_command_blocked import normalise
from ._run_command_text import MAX_SUMMARY_WORDS, NAMES

# --- the read-back ---------------------------------------------------------
_SPELLED = (
    ("&&", " and then "), ("||", " or else "), (">>", " append to "), (";", " then "), ("|", " pipe to "),
    ("&", " and "), (">", " write to "), ("<", " read from "), ("*", " star "), ("_", " underscore "),
    ("`", " backtick "), ("~", " tilde "), ("#", " hash "), ("$", " dollar "), ("[", " open bracket "),
    ("]", " close bracket "), ("(", " open paren "), (")", " close paren "), ("{", " open brace "),
    ("}", " close brace "),
)


def spell_out(command: str) -> str:
    """The command with operators as words, so the read-back keeps the part markdown stripping would drop."""
    for symbol, word in _SPELLED:
        command = command.replace(symbol, word)
    return " ".join(command.split())


def _short_folder(folder: Path) -> str:
    parts = [p for p in folder.parts if p not in (folder.anchor, "")]
    return " ".join(parts[-2:]) if parts else str(folder)


# --- the spoken summary ----------------------------------------------------
_PYTEST_FAILED = re.compile(r"FAILED\s+\S*?(\w+)\.py")
_BRANCH = re.compile(r"On branch ([\w./-]{1,60})")
_EXIT = re.compile(r"Exited with code (-?\d+)")


def _count(text: str, word: str) -> int | None:
    m = re.search(r"(\d+) " + word, text)
    return int(m.group(1)) if m else None


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _first_words(line: str, limit: int = MAX_SUMMARY_WORDS) -> str:
    words = clean_for_speech(line).split()
    text = " ".join(words[:limit])
    return text + (" and so on" if len(words) > limit else "")


def summarise(job: Job, command: str, name: str, timeout: float, detail: bool = True) -> str:
    """At most two spoken sentences about a finished job. Only numbers, a branch and a test file are taken.

    `detail=False` leaves out the last line of output, for text that is written to the action log.
    """
    label = name[:1].upper() + name[1:]
    if job.status == TIMED_OUT:
        minutes = max(1, round(timeout / 60))
        return f"The {name} command timed out after {_plural(minutes, 'minute', 'minutes')} and was stopped."
    if job.status not in (FINISHED, FAILED):
        return f"The {name} command was cancelled."
    tail = job.output_tail
    text = "\n".join(tail)
    cmd = normalise(command)
    if re.search(r"\bpytest\b", cmd) or "npm test" in cmd:
        passed, failed, errors = _count(text, "passed"), _count(text, "failed"), _count(text, "errors?")
        if passed is not None or failed is not None or errors is not None:
            parts = [f"{n} {w}" for n, w in ((passed, "passed"), (failed, "failed"), (errors, "with errors")) if n]
            said = f"{label} finished: " + (", ".join(parts) or "nothing ran")
            if failed and (m := _PYTEST_FAILED.search(text)):
                said += " in " + m.group(1).replace("_", " ")
            return said + "."
    elif cmd.startswith("ruff"):
        if "All checks passed" in text:
            return "Lint check finished: no problems."
        if (found := _count(text, "errors?")) is not None:
            return f"Lint check finished: {_plural(found, 'problem', 'problems')}."
    elif cmd == "git status" and (m := _BRANCH.search(text)):
        state = "nothing to commit" if "nothing to commit" in text else "with changes"
        return f"On {m.group(1)}, {state}."
    if job.status == FINISHED:
        said = f"The {name} command finished."
        last = tail[-1] if tail else ""
    else:
        code = _EXIT.search(tail[-1]) if tail else None
        if tail and tail[-1].startswith("Error:"):
            return f"The {name} command couldn't run."
        said = f"The {name} command failed" + (f" with exit code {code.group(1)}." if code else ".")
        last = tail[-2] if len(tail) > 1 and code else (tail[-1] if tail and not code else "")
    ended = _first_words(last) if detail and not looks_secret(last) else ""
    return said + (" It ended with: " + ended + "." if ended else "")


def _label(command: str) -> str:
    """The spoken noun for a command: "tests", "git status", or its first word."""
    key = normalise(command)
    if key in NAMES:
        return NAMES[key]
    if re.search(r"\bpytest\b|\bnpm test\b", key):
        return "tests"
    first = re.sub(r"[^a-z0-9 ]", "", key.split(" ")[0]) if key else ""
    return first or "shell"

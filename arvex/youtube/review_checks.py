"""The approve step's automatic checks for a Short (#845), moved out of `review.py` (#1766): not repetitive,
licensed media, sourced facts and the channel content rules (#1025). Standard library only: no network, no Claude
call."""

from __future__ import annotations

from pathlib import Path

from . import dialogue, styles
from .plan import ShortFolder
from .policy import T6_OPPONENTS, content_problems, said_problems
from .review_model import _CLIP, _WORD, HISTORY, OWN_KINDS, SAME_HOOK, CheckResult, _read_json, _script


def _words(text: object) -> set[str]:
    return set(_WORD.findall(text.lower())) if isinstance(text, str) else set()


def _overlap(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def earlier(folder: ShortFolder, limit: int = HISTORY) -> list[ShortFolder]:
    """Up to `limit` other Shorts next to this one that are older by name, newest first."""
    try:
        others = sorted((p for p in folder.path.parent.iterdir()
                         if p.is_dir() and p.name < folder.path.name and (p / "script.json").is_file()),
                        key=lambda p: p.name, reverse=True)
    except OSError:
        return []
    return [ShortFolder(p) for p in others[:limit]]


def check_not_repetitive(folder: ShortFolder) -> CheckResult:
    mine = _script(folder)
    hook, topic = _words(mine.get("hook")), (mine.get("topic") or "").strip().lower()
    if not hook:
        return CheckResult("not_repetitive", False, "There's no hook to compare.")
    for other in earlier(folder):
        theirs = _script(other)
        same_topic = topic and topic == (theirs.get("topic") or "").strip().lower()
        if same_topic or _overlap(hook, _words(theirs.get("hook"))) >= SAME_HOOK:
            return CheckResult("not_repetitive", False, f"Too close to {other.path.name}.")
    return CheckResult("not_repetitive", True)


def clips(folder: ShortFolder) -> dict[int, str]:
    """{line: kind} of the clips made so far."""
    found: dict[int, str] = {}
    try:
        names = [p.name for p in folder.visuals.iterdir() if p.is_file()]
    except OSError:
        return found
    for name in names:
        if m := _CLIP.match(name):
            found[int(m.group(1))] = m.group(2)
    return found


def credits(folder: ShortFolder) -> list[dict]:
    data = _read_json(folder.path / "credits.json")
    return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []


def check_licensed_media(folder: ShortFolder) -> CheckResult:
    made = clips(folder)
    if not made:
        return CheckResult("licensed_media", False, "No clips made yet.")
    by_line = {e.get("line"): e for e in credits(folder)}
    missing = [n for n, kind in sorted(made.items()) if kind not in OWN_KINDS
               and not (by_line.get(n, {}).get("licence") and by_line.get(n, {}).get("link"))]
    if missing:
        return CheckResult("licensed_media", False, f"No licence for line {', '.join(map(str, missing))}.")
    return CheckResult("licensed_media", True)


def check_facts_sourced(folder: ShortFolder) -> CheckResult:
    facts = _script(folder).get("facts")
    facts = [f for f in facts if isinstance(f, dict)] if isinstance(facts, list) else []
    unsourced = sum(1 for f in facts if not (isinstance(f.get("url"), str) and f["url"].startswith(("http://", "https://"))))
    if unsourced:
        return CheckResult("facts_sourced", False, f"{unsourced} fact{'s' if unsourced > 1 else ''} without a source.")
    return CheckResult("facts_sourced", True)


def check_content_rules(folder: ShortFolder, library: Path = styles.LIBRARY) -> CheckResult:
    """Our own characters, no real accounts, no money promises (#1025), on the saved script, hand edits included."""
    script = _script(folder)
    point = script.get("point") if isinstance(script.get("point"), list) else []
    shots = script.get("shots") if isinstance(script.get("shots"), list) else []
    speakers = script.get("speakers") if isinstance(script.get("speakers"), list) else []
    lines = [script.get("hook"), *point, script.get("end_line"), *shots, script.get("title")]
    extra = T6_OPPONENTS if script.get("template") == dialogue.TEMPLATE else ()  # a T6 dialogue's opponent role
    found = content_problems(lines, speakers, styles.banned_handles(styles.load(library)), extra)
    if found:
        return CheckResult("content_rules", False, f"Channel rules: {said_problems(found)}.")
    return CheckResult("content_rules", True)


AUTO = {"not_repetitive": check_not_repetitive, "licensed_media": check_licensed_media,
        "facts_sourced": check_facts_sourced, "content_rules": check_content_rules}

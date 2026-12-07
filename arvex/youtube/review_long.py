"""The approve step's automatic checks for a long video (#1114) and the approval fingerprint, moved out of
`review.py` (#1766). Standard library only: no network, no Claude call."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path

from . import styles
from .longscript import affiliate_claims, chapters_of, tool_names, written_texts
from .plan import ShortFolder
from .policy import content_problems, said_problems
from .review_checks import _overlap, clips, credits, earlier
from .review_model import LONG_VIDEO, SHORT, TOOL_OVERLAP, VIDEO, CheckResult, ReviewKind, _script


def check_long_not_repetitive(folder: ShortFolder) -> CheckResult:
    """A long video repeats an earlier one (of the last HISTORY) when the topic is the same or 60% of its tools are."""
    mine = _script(folder)
    topic = (mine.get("topic") or "").strip().lower()
    tools = {t.lower() for t in tool_names(mine)}
    if not topic and not tools:
        return CheckResult("not_repetitive", False, "There's no topic or tool list to compare.")
    for other in earlier(folder):
        theirs = _script(other)
        same_topic = topic and topic == (theirs.get("topic") or "").strip().lower()
        if same_topic or _overlap(tools, {t.lower() for t in tool_names(theirs)}) >= TOOL_OVERLAP:
            return CheckResult("not_repetitive", False, f"Too close to {other.path.name}.")
    return CheckResult("not_repetitive", True)


def check_long_licensed_media(folder: ShortFolder) -> CheckResult:
    """The scenes, the voice and Nova are ours, so the video must exist and any credit it lists must be licensed."""
    if not (folder.path / LONG_VIDEO).is_file():
        return CheckResult("licensed_media", False, "The video isn't made yet.")
    unlicensed = [e for e in credits(folder) if not (e.get("licence") and e.get("link"))]
    if unlicensed:
        return CheckResult("licensed_media", False, f"{len(unlicensed)} credit without a licence.")
    return CheckResult("licensed_media", True)


def check_long_facts_sourced(folder: ShortFolder) -> CheckResult:
    facts = [f for c in chapters_of(_script(folder)) for f in c.get("facts", []) if isinstance(f, dict)]
    if not facts:
        return CheckResult("facts_sourced", False, "There are no facts with sources.")
    unsourced = sum(1 for f in facts if not (isinstance(f.get("url"), str) and f["url"].startswith(("http://", "https://"))))
    if unsourced:
        return CheckResult("facts_sourced", False, f"{unsourced} fact{'s' if unsourced > 1 else ''} without a source.")
    return CheckResult("facts_sourced", True)


def check_long_content_rules(folder: ShortFolder, library: Path = styles.LIBRARY) -> CheckResult:
    """The same channel rules as a Short, plus no affiliate or sponsor claims, on the saved script (hand edits too)."""
    script = _script(folder)
    speakers = script.get("speakers") if isinstance(script.get("speakers"), list) else []
    texts = written_texts(script)
    found = content_problems(texts, speakers, styles.banned_handles(styles.load(library)))
    said = said_problems(found)
    if affiliate_claims(texts):
        said = f"{said} and an affiliate or sponsor claim" if said else "an affiliate or sponsor claim"
    if said:
        return CheckResult("content_rules", False, f"Channel rules: {said}.")
    return CheckResult("content_rules", True)


LONG_AUTO: dict[str, Callable[[ShortFolder], CheckResult]] = {
    "not_repetitive": check_long_not_repetitive, "licensed_media": check_long_licensed_media,
    "facts_sourced": check_long_facts_sourced, "content_rules": check_long_content_rules}


def fingerprint(folder: ShortFolder, kind: ReviewKind = SHORT) -> str:
    """Changes when the script, the credits, any clip or the edited video (`short.mp4`) changes. For a long video:
    when `script.json`, `captions.srt` or `description.txt` changes (the video has its own SHA-256)."""
    h = hashlib.sha256()
    if kind is not SHORT:
        for name in kind.files:
            try:
                h.update(name.encode() + b"\0" + (folder.path / name).read_bytes() + b"\0")
            except OSError:
                h.update(name.encode() + b"\0-\0")
        return h.hexdigest()
    for name in ("script.json", "credits.json"):
        try:
            h.update(name.encode() + b"\0" + (folder.path / name).read_bytes() + b"\0")
        except OSError:
            h.update(name.encode() + b"\0-\0")
    for n, clip_kind in sorted(clips(folder).items()):
        try:
            st = folder.clip(n, clip_kind).stat()
        except OSError:
            continue
        h.update(f"{n}:{clip_kind}:{st.st_size}:{st.st_mtime_ns}\0".encode())
    try:
        st = (folder.path / VIDEO).stat()
        h.update(f"video:{st.st_size}:{st.st_mtime_ns}\0".encode())
    except OSError:
        pass  # not edited yet: approving the clips alone still works, and making the video later voids it
    return h.hexdigest()

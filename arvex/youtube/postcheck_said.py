"""What the post-upload check says and pushes (#1101), moved out of `postcheck.py` (#1766).

Notes and push texts hold channel names, titles and the approved comment only: no token, no URL with a query.
"""

from __future__ import annotations

import re

from .postcheck_model import PHRASES, PUSH_MAX, SIGN_IN_AGAIN, Result


def _reason_of(result: Result) -> str:
    return ", ".join(PHRASES.get(i.id, i.id) for i in result.failed)


def summary_line(results: list[Result]) -> str:
    """"post check: 3 OK, 1 needs you (Byte: no question comment)". Counts and channel names only."""
    if not results:
        return "post check: nothing to check yet"
    ok = sum(r.result == "ok" for r in results)
    bad = [r for r in results if r.result == "failed"]
    waiting = [r for r in results if r.result == "unreached"]
    parts = [f"{ok} OK"] if ok or not (bad or waiting) else []
    if bad:
        parts.append(f"{len(bad)} needs you ({'; '.join(f'{r.name}: {_reason_of(r)}' for r in bad)})")
    if waiting:
        note = SIGN_IN_AGAIN if any(r.note == SIGN_IN_AGAIN for r in waiting) else "couldn't reach YouTube"
        parts.append(f"{len(waiting)} not checked, {note}")
    return "post check: " + ", ".join(parts)


def push_text(result: Result) -> str:
    """One push for a failed Short: channel, title, what failed, and the approved comment when it is missing.
    At most PUSH_MAX characters; no URL with a query."""
    text = f"{result.name} Short \"{result.title}\" went live with problems: {_reason_of(result)}."
    if any(i.id == "question" for i in result.failed) and result.question:
        text += f" Post and pin it in Studio: \"{result.question}\""
    text = re.sub(r"(https?://[^\s?\"]+)\?\S*", r"\1", text)  # a query string can carry a token
    return text if len(text) <= PUSH_MAX else text[:PUSH_MAX - 1].rstrip() + "…"


def spoken(results: list[Result], reached: bool) -> str:
    """The voice answer. `reached` False: YouTube didn't answer, these are the last saved results."""
    if not results:
        return "None of your uploads has gone public in the last two days." if reached else \
            "I couldn't reach YouTube, and I have no saved check yet."
    ok = sum(r.result == "ok" for r in results)
    bad = [r for r in results if r.result == "failed"]
    lead = "" if reached else "I couldn't reach YouTube, so this is the last saved check. "
    if any(r.note == SIGN_IN_AGAIN for r in results):
        lead = "YouTube needs you to sign in again, so this is the last saved check. "
    said = [f"{ok} of {len(results)} {'is' if ok == 1 else 'are'} fine"] if ok or not bad else []
    if bad:
        said.append(f"{len(bad)} needs you: " + "; ".join(f"{r.name}, {_reason_of(r)}" for r in bad))
    body = ", and ".join(said)
    return lead + body[:1].upper() + body[1:] + "."

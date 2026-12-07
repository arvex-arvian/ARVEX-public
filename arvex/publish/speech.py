"""What the publish check says and pushes (#1102): the summary line, the push text and the voice answer.

Split out of `check.py` (#1743). Platform names, titles and short reasons only: no URL with a query.
"""

from __future__ import annotations

import re

from ..youtube import postcheck
from .results import PHRASES, PUSH_MAX, Item, Result


def _reason(result: Result) -> str:
    return ", ".join(PHRASES.get(i.id, i.id) for i in result.failed)


def _youtube(results: list[postcheck.Result]) -> list[Result]:
    return [Result("youtube", r.folder, r.title, r.result, tuple(Item(i.id, i.ok) for i in r.items)) for r in results]


def _youtube_reason(r: postcheck.Result) -> str:
    return ", ".join(postcheck.PHRASES.get(i.id, i.id) for i in r.failed)


def summary_line(results: list[Result], youtube: list[postcheck.Result] | None = None) -> str:
    """"publish check: 4 OK, 1 needs you (Gumroad: price differs), 2 to check by hand (Fiverr, Upwork)". Counts
    and platform names only. YouTube counts come from the post check's saved results."""
    yt = youtube or []
    everything = results + _youtube(yt)
    if not everything:
        return "publish check: nothing to check yet"
    ok = sum(r.result == "ok" for r in everything)
    bad = [(r.name, _reason(r)) for r in results if r.result == "failed"]
    bad += [("YouTube", _youtube_reason(r)) for r in yt if r.result == "failed"]
    hand = sorted({r.name for r in results if r.by_hand})
    waiting = [r for r in everything if r.result == "unreached" and not r.by_hand]
    parts = [f"{ok} OK"] if ok or not (bad or hand or waiting) else []
    if bad:
        parts.append(f"{len(bad)} needs you ({'; '.join(f'{n}: {why}' for n, why in bad)})")
    if hand:
        count = sum(r.by_hand for r in results)
        parts.append(f"{count} to check by hand ({', '.join(hand)})")
    if waiting:
        parts.append(f"{len(waiting)} not checked, couldn't reach the page")
    return "publish check: " + ", ".join(parts)


def push_text(result: Result) -> str:
    """One push for a failed item: platform, title and what failed. At most PUSH_MAX characters; no URL query."""
    text = f"{result.name} \"{result.title}\" has problems: {_reason(result)}."
    text = re.sub(r"(https?://[^\s?\"]+)\?\S*", r"\1", text)
    return text if len(text) <= PUSH_MAX else text[:PUSH_MAX - 1].rstrip() + "…"


def spoken(results: list[Result], reached: bool) -> str:
    """The voice answer. `reached` False: the pages didn't answer, these are the last saved results."""
    if not results:
        return "You have nothing published to check yet." if reached else \
            "I couldn't check, and I have no saved result yet."
    ok = sum(r.result == "ok" for r in results)
    bad = [r for r in results if r.result == "failed"]
    hand = sorted({r.name for r in results if r.by_hand})
    lead = "" if reached else "I couldn't check, so this is the last saved result. "
    waiting = [r for r in results if r.result == "unreached" and not r.by_hand]
    said = [f"{ok} of {len(results)} {'is' if ok == 1 else 'are'} fine"] if ok or not (bad or hand or waiting) else []
    if bad:
        said.append(f"{len(bad)} needs you: " + "; ".join(f"{r.name}, {_reason(r)}" for r in bad))
    if waiting:
        said.append(f"{len(waiting)} couldn't be checked")
    if hand:
        said.append("check " + " and ".join(hand) + " by hand")
    body = ", and ".join(said)
    return lead + body[:1].upper() + body[1:] + "."

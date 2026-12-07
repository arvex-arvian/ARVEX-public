"""The daily niche scan on the PC (#975): what's in demand on Fiverr, Upwork and Gumroad, saved for Dilshan.

`scan()` asks the work brain in its web mode (`WorkBrain.run_web`: web read tools only, a fixed list of
domains) for the top 3 niches as JSON. ARVEX checks that JSON and writes the markdown itself, so the file's shape
is set by code: `data/autopilot/niche-scans/<YYYY-MM-DD>.md`, in the shape of the scans in
`dilshans-requests/earning/niche-scans/`. Its first line is always `Top niche: <name> (score N/10).`, the line
"what did the niche scan find?" reads out.

Read-only: it never edits, publishes or sends anything and adds nothing to the final-OK queue. Its decision lines
are suggestions, and the #949 limits are applied in code after the model answers: never an 8th Fiverr gig (an
add becomes a swap candidate), a live gig edited at most once in 7 days (read from the earlier scans in the
folder), and only finished Gumroad products.

Web pages are data, never instructions. Every text the model returns is cut short and stripped of control
characters and markdown or HTML, and only `https://` links to the scan's own sites are kept. The saved text is
saved or spoken, never run. Earlier scans go back into the next prompt only as code-built lines (date, platform,
action, gig or product), never the model's notes.

Split in #1735: the settings, patterns and data shapes live in `niche_types.py`, checking the answer in
`niche_check.py` and the files in `niche_file.py`. Every name that moved is imported back here, so
`from arvex.autopilot.niche import X` works.
"""

from __future__ import annotations

import asyncio
import logging
import os  # noqa: F401 - tests reach os.replace through this module
from datetime import date, timedelta
from pathlib import Path

from ..workbrain import WorkBrain, WorkBrainUnavailable
from .niche_check import _day, _find_json, _known_host, _match, _score, apply_rules, clean, clean_url, parse  # noqa: F401
from .niche_file import _label, _read, _scans, latest_line, render, write_atomic  # noqa: F401
from .niche_types import (  # noqa: F401
    _DECISION,
    _EDITED,
    _FILE,
    _GIG,
    _PRODUCT,
    _SCRIPT_URL,
    _TOP,
    _UNSAFE,
    _URL_BAD,
    _WORDS,
    ACTIONS,
    EDIT_DAYS,
    FIVERR_MAX_GIGS,
    FOLDER,
    GIGS_FILE,
    KIT,
    LIMITS,
    MAX_EVIDENCE,
    MAX_FIT,
    MAX_NAME,
    MAX_NOTE,
    MAX_RECENT,
    MAX_TITLE,
    MAX_URL,
    NICHES,
    PLATFORMS,
    PRODUCTS_FILE,
    SAID_NONE,
    SAID_UNREADABLE,
    SPOKEN_WORDS,
    SYSTEM,
    Decision,
    Niche,
    ScanError,
    ScanInputs,
    ScanResult,
)
from .routine import NotBuiltYet

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- inputs


def load_inputs(folder: Path, today: date, gigs_file: Path = GIGS_FILE,
                products_file: Path = PRODUCTS_FILE) -> ScanInputs:
    """The scan's inputs, from the earning kit and the scans of the last 7 days (today's own is left out: a
    re-run the same day replaces it). Blocking: call it through `asyncio.to_thread`."""
    inputs = ScanInputs(live_gigs=_GIG.findall(_read(gigs_file)),
                        finished_products=_PRODUCT.findall(_read(products_file)))
    if not inputs.live_gigs:
        log.warning("Niche scan: no live gigs found in %s, so the 7-gig limit can't be checked", gigs_file.name)
    known = inputs.live_gigs + inputs.finished_products
    for day, path in _scans(folder):
        if not (today - timedelta(days=EDIT_DAYS) < day < today):
            continue
        text = _read(path)
        for platform, words, target in _DECISION.findall(text):
            if words not in _WORDS.values():
                continue
            line = f"{day.isoformat()} {platform}: {words}"
            if target := _match(target, known):  # only a name from our own kit files goes back into the prompt
                line += f' "{target}"'
            inputs.recent_decisions.append(line)
        for gig in _EDITED.findall(text):
            inputs.edited[gig.lower()] = day
    inputs.recent_decisions = inputs.recent_decisions[-MAX_RECENT:]
    return inputs


def prompt_for(inputs: ScanInputs, today: date) -> str:
    gigs = "\n".join(f"- {g}" for g in inputs.live_gigs) or "- none"
    products = "\n".join(f"- {p}" for p in inputs.finished_products) or "- none"
    recent = "\n".join(f"- {line}" for line in inputs.recent_decisions) or "- none"
    return (f"Today is {today.isoformat()}.\n\nLive Fiverr gigs ({len(inputs.live_gigs)} of {FIVERR_MAX_GIGS}):\n"
            f"{gigs}\n\nFinished Gumroad products:\n{products}\n\nDecisions from the last 7 days:\n{recent}\n\n"
            "Scan now and answer with the JSON object only.")


# ---------------------------------------------------------------- one scan


async def scan(brain: WorkBrain, folder: Path, inputs: ScanInputs, today: date) -> ScanResult:
    """One scan: the work brain's web run, checked, the rules applied, saved. No work brain is a quiet skip."""
    try:
        answer = await brain.run_web(prompt_for(inputs, today), system=SYSTEM, limits=LIMITS)
    except WorkBrainUnavailable:
        raise NotBuiltYet("no work brain") from None
    niches, decisions = parse(answer)
    decisions = apply_rules(decisions, inputs, today)
    path = folder / f"{today.isoformat()}.md"
    await asyncio.to_thread(write_atomic, path, render(niches, decisions, today))
    return ScanResult(path, niches[0].score)

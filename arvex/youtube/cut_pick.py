"""Claude's pick of the tip for a Sunday cut (#1115), moved out of `cut.py` (#1766).

Claude gets the transcript as numbered sentences, as data, and returns numbers only, so a cut can never land
mid-word. Its reply is checked (`pick_problems`), with one fix pass, else "nothing saved". Transcript text never
reaches the log.
"""

from __future__ import annotations

import asyncio
import json

from .cut_find import transcript
from .cut_model import (
    CUT_FIX,
    CUT_SYSTEM,
    HOOK_MAX,
    LINK_WORDS,
    MAX_SECONDS,
    MIN_SECONDS,
    PICK_TIMEOUT,
    SAID_NO_TIP,
    SAID_UNREACHABLE,
    Brain,
    CutError,
    LongSource,
    Pick,
    Sentence,
    log,
)
from .policy import content_problems, said_problems
from .review import LETTERS, OPTION_TITLE_MAX, options_of
from .words import script_words


def parse_pick(reply: str) -> Pick:
    """The pick in a reply. ValueError when it isn't JSON in the agreed shape (`pick_problems` judges the rest)."""
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON")
    data = json.loads(reply[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("not an object")
    first, last, topic, options = data.get("first"), data.get("last"), data.get("topic"), data.get("options")
    if not all(isinstance(n, int) and not isinstance(n, bool) for n in (first, last)) or not isinstance(topic, str):
        raise ValueError("first, last and topic are needed")
    if not isinstance(options, dict):
        raise ValueError("no options")
    clean = {k: {"hook": " ".join(str(o.get("hook", "")).split()), "title": " ".join(str(o.get("title", "")).split())}
             for k, o in options.items() if isinstance(o, dict)}
    return Pick(first, last, " ".join(topic.split())[:60], clean)


def pick_problems(pick: Pick, sents: list[Sentence], banned: list[str] | None = None) -> list[str]:
    """What is wrong with `pick`; empty when it is a clean cut. Any left after the fix pass means nothing is saved."""
    found: list[str] = []
    if not (1 <= pick.first <= pick.last <= len(sents)):
        return ["first and last must be sentence numbers, first before or equal to last"]
    first, last = sents[pick.first - 1], sents[pick.last - 1]
    seconds = last.end - first.start
    if not MIN_SECONDS <= seconds <= MAX_SECONDS:
        found.append(f"the cut is {seconds:.0f} s but must be {MIN_SECONDS:.0f} to {MAX_SECONDS:.0f} s")
    if last.chapter - first.chapter > 1:
        found.append("the cut must stay in one chapter or two neighbouring chapters")
    lead = (script_words(first.text) or [""])[0].lower()
    if lead in LINK_WORDS:
        found.append(f"the first sentence starts with '{lead}', so it leans on an earlier sentence")
    if options_of({"options": pick.options}) is None:
        found.append(f"options must be exactly A, B and C, each with a hook and a title of 1 to {OPTION_TITLE_MAX} "
                     "characters")
    else:
        for letter in LETTERS:
            if len(script_words(pick.options[letter]["hook"])) > HOOK_MAX:
                found.append(f"the hook of option {letter} is over {HOOK_MAX} words")
    if not pick.topic:
        found.append("the topic is empty")
    spoken = [s.text for s in sents[pick.first - 1:pick.last]]
    texts = [*spoken, pick.topic, *(v for o in pick.options.values() for v in o.values())]
    if rules := content_problems(texts, ["Nova"], banned or []):
        found.append(f"channel rules: {said_problems(rules)}")
    return found


async def _ask(brain: Brain, system: str, prompt: str) -> str | None:
    try:
        return await asyncio.wait_for(brain(system, prompt), PICK_TIMEOUT)
    except Exception as exc:  # never the prompt or the reply in the log
        log.warning("Cut: the Claude call failed (%s)", type(exc).__name__)
        return None


async def pick(src: LongSource, sents: list[Sentence], brain: Brain, banned: list[str] | None = None) -> Pick:
    """Claude's pick, checked, with one fix pass. Raises CutError when no clean cut comes back."""
    user = f"Chapters and sentences of the long video (data):\n<<<\n{transcript(src, sents)}\n>>>"
    reply = await _ask(brain, CUT_SYSTEM, user)
    if reply is None:
        raise CutError(SAID_UNREACHABLE)
    chosen: Pick | None = None
    try:
        chosen = parse_pick(reply)
        found = pick_problems(chosen, sents, banned)
    except ValueError:
        found = ["the reply was not valid JSON in the agreed shape"]
    if chosen is not None and not found:
        return chosen
    shown = json.dumps({"first": chosen.first, "last": chosen.last, "topic": chosen.topic, "options": chosen.options},
                       ensure_ascii=False) if chosen else reply.strip()[:2000]
    fix = CUT_FIX.replace("PICK", shown).replace("PROBLEMS", "; ".join(found))
    fixed = await _ask(brain, CUT_SYSTEM, f"{user}\n\n{fix}")
    if fixed is not None:
        try:
            second = parse_pick(fixed)
        except ValueError:
            raise CutError(SAID_NO_TIP) from None
        if not pick_problems(second, sents, banned):
            return second
    raise CutError(SAID_NO_TIP)

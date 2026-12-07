"""The channel rules (#1025) a Short's script must keep, moved out of `policy.py` (#1768).

Plain regex checks, standard library only. `policy.py` imports every name back, so
`from arvex.youtube.policy import X` keeps working.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from .dialogue import LINES_MAX, LINES_MIN, OPPONENTS

# --- channel rules (#1025): plain regex checks on a script, with or without a style template ---

OWN_CAST = ("Revo", "Nova", "Byte", "USER")
_OWN = {name.lower() for name in OWN_CAST}
_HANDLE = re.compile(r"(?<![\w.])@[A-Za-z0-9_][A-Za-z0-9_.]*")
_AMOUNT = r"(?:[$£€]\s?[\d,.]+\s*k?|[\w,.-]+\s+(?:dollars|bucks|usd|pounds|quid|euros|rupees))"
_PER = r"\s*(?:a|an|per|every|each|/)\s*(?:hour|day|week|month|year)\b"
_MONEY = (
    re.compile(r"\b(?:get|gets|getting|got|make you|makes you|making you|become|becoming)\s+(?:\w+\s+)?rich\b"),
    re.compile(r"\brich quick\b|\bget[- ]rich\b"),
    re.compile(r"\bguarante\w*\s+(?:\w+\s+)?(?:income|money|returns?|profits?|earnings|payouts?)\b"),
    re.compile(r"\bpassive income\b|\bfinancial freedom\b|\bquit your (?:day )?job\b"),
    re.compile(r"\b(?:make|makes|making|made|earn|earns|earning|earned|bring in|pull in|income of|profit of)\b"
               r"(?:\W+\w+){0,4}?\W+" + _AMOUNT + _PER),
    re.compile(r"\b(?:make|earn|making|earning)\s+(?:easy|fast|quick|free|real|extra)\s+(?:money|cash|income)\b"),
)

T6_OPPONENTS = tuple(OPPONENTS.values())  # the made-up roles a T6 dialogue adds to our own cast

RULE_CAST = "a character that isn't ours"
RULE_ACCOUNT = "a real account named"
RULE_MONEY = "a money promise"
RULE_REAL = "a real brand or person"

# A "Top 5" Short (#1104) names only invented or generic things. A blocklist, so it can't be complete: the prompt asks
# for generic names too, and Dilshan's preview is the real backstop. Matched as whole words, any case.
REAL_NAMES = (
    "tesla", "ford", "toyota", "honda", "ferrari", "porsche", "lamborghini", "bmw", "mercedes", "audi", "nissan",
    "mazda", "volkswagen", "chevrolet", "bugatti", "mclaren", "subaru", "hyundai",
    "openai", "chatgpt", "gpt", "anthropic", "claude", "gemini", "copilot", "midjourney", "perplexity", "grok",
    "deepseek", "sora", "elevenlabs", "grammarly", "canva", "capcut", "codex",
    "lastpass", "1password", "bitwarden", "dashlane", "nordvpn", "norton", "mcafee", "kaspersky", "avast",
    "google", "microsoft", "nvidia", "samsung", "intel", "facebook", "whatsapp",
    "musk", "bill gates", "steve jobs", "mark zuckerberg", "jeff bezos", "sam altman",
    "linus torvalds", "satya nadella", "tim cook", "sundar pichai", "jensen huang", "mrbeast", "taylor swift",
    "trump", "biden", "obama",
)


@dataclass(frozen=True)
class RuleBreak:
    """One broken channel rule. `said` is safe to say aloud; `detail` (the name or phrase) goes in the file only."""

    said: str
    detail: str

    def __str__(self) -> str:
        return f"{self.said}: {self.detail}"


def _plain(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text.lower()).split())


def content_problems(lines: Iterable[object], speakers: Iterable[object],
                     banned_handles: Iterable[str] = (), extra_cast: Iterable[str] = (),
                     real_names: bool = False) -> list[RuleBreak]:
    """What breaks the channel rules: a speaker not in OWN_CAST (or `extra_cast`, a T6 opponent's role), any
    @handle or source account named in the spoken lines or shots, or a money or get-rich promise. With `real_names`
    (a "Top 5" Short) a real brand or person from REAL_NAMES breaks them too. Empty when the script keeps every rule."""
    found: list[RuleBreak] = []
    cast = _OWN | {name.lower() for name in extra_cast}
    for speaker in dict.fromkeys(s.strip() if isinstance(s, str) else "" for s in speakers):
        if speaker.lower() not in cast:
            found.append(RuleBreak(RULE_CAST, speaker[:40] or "a blank speaker"))
    texts = [t for t in lines if isinstance(t, str)]
    plain = f" {' '.join(_plain(t) for t in texts)} "
    named = [m.group(0) for t in texts for m in _HANDLE.finditer(t)]
    for handle in banned_handles:
        words = _plain(handle.lstrip("@"))
        if words and f" {words} " in plain:
            named.append("@" + handle.lstrip("@"))
    for handle in dict.fromkeys(h.lower() for h in named):
        found.append(RuleBreak(RULE_ACCOUNT, handle[:40]))
    if real_names:
        for name in REAL_NAMES:
            if f" {_plain(name)} " in plain:
                found.append(RuleBreak(RULE_REAL, name))
    lowered = " ".join(" ".join(t.lower().split()) for t in texts)
    for pattern in _MONEY:
        if m := pattern.search(lowered):
            found.append(RuleBreak(RULE_MONEY, m.group(0)[:60]))
            break  # one is enough to fail, and one fix request covers it
    return found


def dialogue_problems(speakers: list[str], lines: int, main: str, opponent: str) -> list[RuleBreak]:
    """The shape rules of a T6 dialogue (#1108): 6 to 12 lines, exactly two speakers (`main` and `opponent`)
    taking turns, `main` opening. `speakers` is one name per line; `lines` is the number of spoken lines."""
    found: list[RuleBreak] = []
    if not LINES_MIN <= lines <= LINES_MAX:
        found.append(RuleBreak("too few or too many lines", f"{lines} lines, need {LINES_MIN} to {LINES_MAX}"))
    names = [s.strip().lower() for s in speakers]
    distinct = {n for n in names if n}
    if len(distinct) > 2:
        found.append(RuleBreak("more than two speakers", f"{len(distinct)} speakers, need exactly 2"))
    elif len(names) != lines or len(distinct) < 2 or any(a == b for a, b in zip(names, names[1:], strict=False)):
        found.append(RuleBreak("lines that don't take turns", "two speakers, one line each, in turn"))
    elif distinct != {main.lower(), opponent.lower()}:
        found.append(RuleBreak(RULE_CAST, "the cast must be the character and its one opponent"))
    if names and names[0] != main.lower():
        found.append(RuleBreak(f"{main} doesn't open it", "the character speaks the first line"))
    return found


QUESTION_WORDS_MAX = 15
_QUESTION_LINK = re.compile(r"https?://|www\.|\b\w[\w-]*\.[a-z]{2,}\b|#\w", re.IGNORECASE)  # a.b is a domain here
_SENTENCE_END = re.compile(r"[.!?]\s")


def question_problems(question: str, banned_handles: Iterable[str] = ()) -> list[str]:
    """What is wrong with a Short's question comment (#1305): one sentence ending in "?", 15 words or fewer, no link
    or hashtag, and the channel rules. In our own words, never the question's text, so it is safe to log."""
    text = " ".join(question.split())
    if not text:
        return ["there is no question for the comments"]
    found: list[str] = []
    words = sum(1 for token in text.split() if re.search(r"\w", token))
    if words > QUESTION_WORDS_MAX:
        found.append(f"the question is {words} words, need {QUESTION_WORDS_MAX} or fewer")
    if not text.endswith("?") or _SENTENCE_END.search(text):
        found.append("the question must be one sentence ending in a question mark")
    if _QUESTION_LINK.search(text):
        found.append("the question has a link or hashtag")
    found += list(dict.fromkeys(f"the question has {r.said}" for r in content_problems([text], [], banned_handles)))
    return found


def said_problems(found: Iterable[RuleBreak]) -> str:
    """'a character that isn't ours and a money promise': each kind once, never the name or phrase itself."""
    kinds = list(dict.fromkeys(r.said for r in found))
    if len(kinds) <= 1:
        return "".join(kinds)
    return ", ".join(kinds[:-1]) + f" and {kinds[-1]}"

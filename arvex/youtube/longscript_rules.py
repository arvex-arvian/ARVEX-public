"""The rules a long video script must keep (#1114), moved out of `longscript.py` (#1768).

The script's shape (kinds, chapter and word limits, scene fields), reading a saved script, and `long_problems`.
Standard library only. `longscript.py` imports every name back, so `from arvex.youtube.longscript import X` keeps
working.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from urllib.parse import urlparse

from .policy import content_problems, said_problems
from .words import script_words

SPEAKER = "Nova"
KINDS = ("title", "tool", "steps", "outro")
MIN_CHAPTERS, MAX_CHAPTERS = 3, 12
MIN_WORDS, MAX_WORDS = 700, 1150  # about 5 to 8 minutes of Nova's voice
TITLE_MAX = 100  # YouTube's own limit for the video title
CHAPTER_TITLE_MAX = 60
# What each kind of scene shows: field -> max characters. Lists: (min items, max items, max characters each).
FIELDS: dict[str, dict[str, int]] = {
    "title": {"title": 40, "kicker": 50},
    "tool": {"name": 28, "what": 70, "free_plan": 40, "site": 40},
    "steps": {"heading": 40},
    "outro": {"line": 60},
}
LISTS: dict[str, dict[str, tuple[int, int, int]]] = {
    "steps": {"steps": (2, 4, 60)},
    "outro": {"recap": (1, 10, 20)},
}
_SITE = re.compile(r"^[a-z0-9][a-z0-9-]*(\.[a-z0-9][a-z0-9-]*)+$")

# Sponsor and affiliate claims. A negated mention ("No sponsors, no affiliate links.") is what Nova should say.
_NEGATED = re.compile(r"\b(?:no|not|never|without|zero|nothing|isn't|aren't|wasn't)\s+(?:\w+\s+){0,2}?"
                      r"(?:affiliate|sponsor\w*|paid)\b"
                      r"(?:\s+(?:links?|codes?|deals?|content|promotions?|partnerships?))?")
_AFFILIATE = tuple(re.compile(p) for p in (
    r"\baffiliate\b", r"\bsponsor(?:ed|s|ship)?\b", r"\b(?:promo|discount|coupon) code\b",
    r"\buse my (?:link|code)\b", r"\bpaid (?:partnership|promotion)\b", r"\breferral (?:link|code)\b",
    r"\blink in (?:the |my )?(?:bio|comments?)\b"))


# --- reading a saved script (review, preview and the job read it the same way) ---

def chapters_of(script: dict) -> list[dict]:
    raw = script.get("chapters")
    return [c for c in raw if isinstance(c, dict)] if isinstance(raw, list) else []


def tool_names(script: dict) -> list[str]:
    out = []
    for chapter in chapters_of(script):
        data = chapter.get("data")
        name = data.get("name") if isinstance(data, dict) else None
        if chapter.get("kind") == "tool" and isinstance(name, str) and name.strip():
            out.append(" ".join(name.split()))
    return out


def written_texts(script: dict) -> list[str]:
    """Every piece of text that is spoken or shown, for the channel rules."""
    texts: list[str] = [script.get("title")] if isinstance(script.get("title"), str) else []
    for chapter in chapters_of(script):
        texts += [t for t in (chapter.get("title"), chapter.get("say")) if isinstance(t, str)]
        data = chapter.get("data")
        for value in (data.values() if isinstance(data, dict) else ()):
            if isinstance(value, str):
                texts.append(value)
            elif isinstance(value, list):
                texts += [v for v in value if isinstance(v, str)]
    return texts


def spoken_words(script: dict) -> int:
    return sum(len(script_words(c["say"])) for c in chapters_of(script) if isinstance(c.get("say"), str))


def affiliate_claims(texts: Iterable[str]) -> list[str]:
    """The affiliate, sponsor or promo phrases in `texts` (a negated "no affiliate links" is fine)."""
    lowered = " ".join(" ".join(t.lower().split()) for t in texts if isinstance(t, str))
    lowered = _NEGATED.sub(" ", lowered)
    return [m.group(0) for pattern in _AFFILIATE if (m := pattern.search(lowered))]


# --- the rules ---

def _http(url: object) -> bool:
    if not isinstance(url, str):
        return False
    parts = urlparse(url.strip())
    return parts.scheme in ("http", "https") and bool(parts.netloc)


def _chapter_problems(n: int, chapter: dict) -> list[str]:
    kind, where = chapter.get("kind"), f"chapter {n}"
    if kind not in KINDS:
        return [f"{where} has an unknown kind"]
    found = []
    title = chapter.get("title")
    if not (isinstance(title, str) and 1 <= len(title.strip()) <= CHAPTER_TITLE_MAX):
        found.append(f"{where} needs a title of {CHAPTER_TITLE_MAX} characters or fewer")
    say = chapter.get("say")
    if not (isinstance(say, str) and say.strip()):
        found.append(f"{where} has nothing to say")
    facts = chapter.get("facts")
    facts = facts if isinstance(facts, list) else []
    if kind == "tool" and not facts:
        found.append(f"{where} (a tool) has no fact with a source")
    if any(not (isinstance(f, dict) and isinstance(f.get("claim"), str) and f["claim"].strip()
                and _http(f.get("url"))) for f in facts):
        found.append(f"{where} has a fact without an http(s) source")
    data = chapter.get("data")
    data = data if isinstance(data, dict) else {}
    for name, limit in FIELDS[kind].items():
        value = data.get(name)
        if not (isinstance(value, str) and 1 <= len(value.strip()) <= limit):
            found.append(f"{where} needs {name} of {limit} characters or fewer")
        elif name == "site" and not _SITE.fullmatch(value.strip().lower()):
            found.append(f"{where} site must be a plain domain such as example.com")
    for name, (low, high, limit) in LISTS.get(kind, {}).items():
        items = data.get(name)
        if not (isinstance(items, list) and low <= len(items) <= high
                and all(isinstance(i, str) and 1 <= len(i.strip()) <= limit for i in items)):
            found.append(f"{where} needs {low} to {high} {name} of {limit} characters or fewer")
    return found


def long_problems(script: dict, banned: Iterable[str] = ()) -> list[str]:
    """What breaks the rules, as short sentences for a fix request. Empty when the script is fine."""
    chapters = chapters_of(script)
    found: list[str] = []
    if not MIN_CHAPTERS <= len(chapters) <= MAX_CHAPTERS:
        found.append(f"it needs {MIN_CHAPTERS} to {MAX_CHAPTERS} chapters, it has {len(chapters)}")
    if chapters and (chapters[0].get("kind") != "title" or chapters[-1].get("kind") != "outro"):
        found.append("the first chapter must be kind title and the last kind outro")
    if any(c.get("kind") in ("title", "outro") for c in chapters[1:-1]):
        found.append("title and outro appear only once, at the start and the end")
    title = script.get("title")
    if not (isinstance(title, str) and 1 <= len(title.strip()) <= TITLE_MAX):
        found.append(f"the video title needs 1 to {TITLE_MAX} characters")
    for n, chapter in enumerate(chapters):
        found += _chapter_problems(n, chapter)
    words = spoken_words(script)
    if not MIN_WORDS <= words <= MAX_WORDS:
        found.append(f"it has {words} spoken words, it needs {MIN_WORDS} to {MAX_WORDS}")
    speakers = script.get("speakers") if isinstance(script.get("speakers"), list) else []
    texts = written_texts(script)
    broken = content_problems(texts, speakers or [SPEAKER], banned)
    if broken:
        found.append(f"channel rules: {said_problems(broken)}")
    if affiliate_claims(texts):
        found.append("it makes an affiliate or sponsor claim")
    return found

"""The AI character's script rules, prompts and history (#933), moved out of `character.py` (#1766).

`problems()` says what breaks the rules in our own words, never the script's text. Folder names come from
`slugify()` only.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from pathlib import Path

from . import policy
from .character_profile import (
    _LINK,
    BANNED,
    CAPTION_MAX,
    CHARACTER_FIX,
    CHARACTER_SYSTEM,
    FOLDER_RE,
    HISTORY,
    HOOK_MAX,
    PACK_MD,
    POINT_MAX,
    POINT_MIN,
    SCRIPT,
    TITLE_MAX,
    WORDS_MAX,
    WORDS_MIN,
    Profile,
)
from .character_script import CharacterScript, count_words, on_allowed_site
from .review import SAME_HOOK, _overlap, _words


def problems(script: CharacterScript, profile: Profile, earlier: Sequence[str] = (),
             banned: Sequence[str] = (), banned_handles: Sequence[str] = ()) -> list[str]:
    """What breaks the rules, in our own words (never the script's text, so it is safe to log): length, hook,
    sources, a repeated hook, banned words, and the Shorts content rules (an @handle or a source account, a money
    promise). `earlier` is the hooks of earlier videos, `banned` extra words such as the owner's name,
    `banned_handles` the style guides' source accounts."""
    found: list[str] = []
    hook_words = count_words(script.hook)
    if not hook_words:
        found.append("there is no hook")
    elif hook_words > HOOK_MAX:
        found.append(f"the hook is {hook_words} words, need {HOOK_MAX} or fewer")
    if not POINT_MIN <= len(script.point) <= POINT_MAX:
        found.append(f"{len(script.point)} point sentences, need {POINT_MIN} to {POINT_MAX}")
    words = script.words()
    if not WORDS_MIN <= words <= WORDS_MAX:
        found.append(f"{words} spoken words with the end line, need {WORDS_MIN} to {WORDS_MAX}")
    if not script.facts:
        found.append("no facts with a source, need at least one")
    for n, fact in enumerate(script.facts, 1):
        if not on_allowed_site(fact.url, profile.source_domains):
            found.append(f"fact {n} has no https link on one of the allowed sites")
    hook = _words(script.hook)
    if any(_overlap(hook, _words(old)) >= SAME_HOOK for old in earlier):
        found.append("the hook repeats an earlier video's hook")
    if not script.title or len(script.title) > TITLE_MAX:
        found.append(f"the title must be 1 to {TITLE_MAX} characters")
    if not script.caption or len(script.caption) > CAPTION_MAX:
        found.append(f"the caption must be 1 to {CAPTION_MAX} characters")
    shown = [script.topic, *script.spoken(), *script.headlines, script.title, script.caption]
    words_out = [w.lower() for w in (*BANNED, *banned) if w.strip()]
    for word in words_out:
        if any(re.search(rf"\b{re.escape(word)}\b", line, re.IGNORECASE) for line in shown):
            found.append(f"it names {word!r}, which must not appear (say AI tools)")
    if any(_LINK.search(line) for line in [*script.spoken(), *script.headlines]):
        found.append("a spoken line or headline has a link, email or phone number")
    caught = policy.content_problems(shown, [], banned_handles)  # the same rules as every other Short
    found += list(dict.fromkeys(f"it has {rule.said}" for rule in caught))
    return found


def question_problems(script: CharacterScript, banned: Sequence[str] = (),
                      banned_handles: Sequence[str] = ()) -> list[str]:
    """What is wrong with the question comment (#1305): the shared Shorts rules plus the banned words. Kept apart
    from `problems()` because a question still broken after the fix pass drops the question, not the video."""
    found = policy.question_problems(script.question, banned_handles)
    words_out = [w.lower() for w in (*BANNED, *banned) if w.strip()]
    if any(re.search(rf"\b{re.escape(w)}\b", script.question, re.IGNORECASE) for w in words_out):
        found.append("the question names a word that must not appear (say AI tools)")
    return found


def system_prompt(profile: Profile, earlier: Sequence[tuple[str, str]]) -> str:
    """CHARACTER_SYSTEM for this profile; `earlier` is (topic, hook) of the latest videos."""
    history = "\n".join(f"- {topic}: {hook}" for topic, hook in earlier) or "- none yet"
    return fill(CHARACTER_SYSTEM, name=profile.name, niche=profile.niche, poses=", ".join(profile.poses),
                domains=", ".join(profile.source_domains), history=history)


def fix_prompt(script: CharacterScript | None, reply: str, found: Sequence[str]) -> str:
    shown = json.dumps(script.draft_json(), ensure_ascii=False) if script is not None else reply.strip()
    return fill(CHARACTER_FIX, draft=shown, problems="; ".join(found))


def fill(template: str, **values: str) -> str:
    """Fill the UPPERCASE placeholders in one pass, so inserted text is never itself substituted."""
    pattern = re.compile("|".join(re.escape(k.upper()) for k in values))
    return pattern.sub(lambda m: values[m.group(0).lower()], template)


def slugify(topic: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", topic.lower()).strip("-")[:50].strip("-")
    return slug or "video"


def earlier_videos(root: Path, limit: int = HISTORY) -> list[tuple[str, str]]:
    """(topic, hook) of the newest `limit` videos made under `root` (those with a post pack), newest first.
    Unreadable ones are skipped."""
    try:
        folders = sorted((p for p in root.iterdir()
                          if p.is_dir() and FOLDER_RE.match(p.name) and (p / PACK_MD).is_file()),
                         key=lambda p: p.name, reverse=True)
    except OSError:
        return []
    found: list[tuple[str, str]] = []
    for folder in folders:
        try:
            data = json.loads((folder / SCRIPT).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("hook"), str):
            found.append((str(data.get("topic", "")), data["hook"]))
        if len(found) >= limit:
            break
    return found

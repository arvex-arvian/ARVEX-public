# Command router local pass: fuzzy scoring of the words against every target's examples.
# Part of arvex/intent.py (#1728).

from __future__ import annotations

import difflib

from .intent_base import (
    _OPPOSITES,
    FREE_SLOT_PENALTY,
    LOCAL,
    LOCAL_ACT,
    LOCAL_FLOOR,
    LOCAL_MARGIN,
    MAX_SLOT_WORDS,
    Routed,
    Target,
)
from .intent_slots import _SLOT_PARSERS, _slot_value
from .intent_words import _light, _prepared, _word

# ------------------------------------------------------------------ the local pass


def _ratio(a: str, b: str) -> float:
    """difflib's ratio, or 0 when its cheap upper bounds already say it is below `LOCAL_FLOOR`."""
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    if matcher.real_quick_ratio() < LOCAL_FLOOR or matcher.quick_ratio() < LOCAL_FLOOR:
        return 0.0
    return matcher.ratio()


def _similar(a: str, b: str) -> float:
    """The closer of the two wordings as said and with their words sorted, so word order counts for little."""
    plain = _ratio(a, b)
    sorted_a, sorted_b = " ".join(sorted(a.split())), " ".join(sorted(b.split()))
    if plain == 1.0 or (sorted_a == a and sorted_b == b):
        return plain
    return max(plain, _ratio(sorted_a, sorted_b))


def _opposed(words: list[str], example: list[str]) -> bool:
    return any(_OPPOSITES.get(w) in example and w not in example for w in words)


def _score(words: list[str], light: list[str], example: str) -> tuple[float, dict]:
    """How well the words fit one example, and its slot's value. A slot example compares the words around
    each possible span with the example's own words, and the span must parse as the slot."""
    slot, own, literal = _prepared(example)
    if not slot:
        if _opposed(words, list(own)):
            return 0.0, {}
        return _similar(" ".join(words), literal), {}
    best, args = 0.0, {}
    for i in range(len(words)):
        for j in range(i + 1, min(len(words), i + MAX_SLOT_WORDS) + 1):
            around = words[:i] + words[j:]
            # Only spans that leave about as many words as the example has around its slot can fit it well.
            if not around or abs(len(around) - len(own)) > 1 or _opposed(around, list(own)):
                continue
            score = _similar(" ".join(around), literal)
            if slot not in _SLOT_PARSERS:  # free text fits anything, so a long span is a weaker fit
                score -= FREE_SLOT_PENALTY * (j - i)
            if score <= best:
                continue
            value = _slot_value(slot, " ".join(light[i:j]))
            if value is not None:
                best, args = score, {slot: value}
    return best, args


def route_local(text: str, targets: list[Target]) -> tuple[Routed, bool]:
    """The best target for `text` and whether it is sure. A sure pick has `how` local; else `how` is none."""
    light = _light(text)
    words = [_word(w) for w in light]
    if not words:
        return Routed(), False
    scores: dict[str, tuple[float, dict, Target]] = {}
    for target in targets:
        for example in target.examples:
            score, args = _score(words, light, example)
            if score > scores.get(target.name, (-1.0,))[0]:
                scores[target.name] = (score, args, target)
    ranked = sorted(scores.values(), key=lambda s: -s[0])
    if not ranked:
        return Routed(), False
    best, args, target = ranked[0]
    runner_up = ranked[1][0] if len(ranked) > 1 else 0.0
    if best >= LOCAL_ACT and best - runner_up >= LOCAL_MARGIN:
        return Routed(target, args, LOCAL, round(best, 2)), True
    return Routed(confidence=round(best, 2)), False

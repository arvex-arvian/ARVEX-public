"""The TV voice fast path: a short TV command to (tool name, args) without Claude (split out of `tv.py`, #1746)."""

from __future__ import annotations

import re

from . import strip_fillers
from .pc import _ONES, _TENS

_TV = r"(?:the |my )?(?:tv|t v|telly|television)"
_NUM_WORDS = {w: i for i, w in enumerate(_ONES)} | {w: 10 * i for i, w in enumerate(_TENS) if w != "_"}
_NUMBER = r"(\d{1,3}|one hundred|[a-z]+(?: (?!percent\b)[a-z]+)?)(?: percent)?"
_RULES: tuple[tuple[re.Pattern[str], str], ...] = tuple((re.compile(p), kind) for p, kind in (
    (rf"(?:turn|switch|shut|power) (?:off {_TV}|{_TV} off)|(?:shut|power) (?:down {_TV}|{_TV} down)|{_TV} off",
     "off"),
    (rf"pause {_TV}|{_TV} pause|pause (?:it )?on {_TV}", "pause"),
    (rf"(?:play|resume|unpause) {_TV}|{_TV} (?:play|resume)", "play"),
    (r"(?:switch|change|put|set|turn|go)\b.*\b(?:hdmi\d?|input|source)\b.*", "remote"),
    (rf"(?:turn|switch|power) (?:on {_TV}|{_TV} on)|wake(?: up)? {_TV}(?: up)?|{_TV} on", "on"),
    (rf"is {_TV} (?:on|off|switched on|turned on)", "status"),
    (rf"(?:open|launch|start|put on|put|play) ([a-z0-9 ]{{1,30}}?) on {_TV}", "app"),
    (rf"(?:turn )?{_TV} volume (up|down)|turn {_TV} (?:volume )?(up|down)|turn (up|down) {_TV}(?: volume)?",
     "step"),
    (rf"(?:(?:set|put|turn) )?{_TV} volume (?:to |at |on )?{_NUMBER}|"
     rf"(?:set|put|turn) {_TV} (?:volume )?(?:to|at|on) {_NUMBER}", "set"),
    (rf"(un)?mute {_TV}|{_TV} (un)?mute", "mute"),
))
_IS_TV = re.compile(r"\b(?:tv|t v|telly|television)\b")


def _number(words: str) -> int | None:
    if words.isdigit():
        return int(words)
    if words == "one hundred":
        return 100
    parts = words.split()
    if not parts or any(p not in _NUM_WORDS for p in parts):
        return None
    if len(parts) == 2 and (_NUM_WORDS[parts[0]] < 20 or not 0 < _NUM_WORDS[parts[1]] < 10):
        return None  # "twenty five", never "five twenty"
    return sum(_NUM_WORDS[p] for p in parts)


def tv_command(text: str) -> tuple[str, dict] | None:
    """(tool name or "remote", tool args) for a short TV command, else None. Needs the word TV, telly or television."""
    t = strip_fillers(text.replace("-", " ")).replace("tv s ", "tv ")
    if not _IS_TV.search(t) or len(t.split()) > 10:
        return None
    for pattern, kind in _RULES:
        found = pattern.fullmatch(t)
        if not found:
            continue
        groups = [g for g in found.groups() if g is not None]
        if kind == "remote":
            return "remote", {}
        if kind in ("on", "off", "pause", "play", "status"):
            return "tv_power", {"action": kind}
        if kind == "app":
            return "tv_app", {"app": re.sub(r"^the | app$", "", groups[0].strip())}
        if kind == "step":
            return "tv_volume", {"action": groups[0]}
        if kind == "set":
            n = _number(groups[0])
            return None if n is None else ("tv_volume", {"action": "set", "percent": n})
        return "tv_volume", {"action": "unmute" if groups else "mute"}
    return None

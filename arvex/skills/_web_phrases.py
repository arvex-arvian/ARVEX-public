"""The web skill's spoken phrases and how they are matched, as a mixin of `WebSkill`. Split from web.py (#1748)."""

from __future__ import annotations

import re

from ._web_sites import ALL_REPORTS, MAX_QUERY_WORDS, SITES, _plain, find_site

_NUMBER_WORDS = {w: n for n, w in enumerate("one two three four five six seven eight nine".split(), start=1)}
_ON_SCREEN = re.compile(r"(.+?)\s+on\s+(?:screen|display|monitor)\s+([1-9]|" + "|".join(_NUMBER_WORDS) + ")")
# "everything" only after "show me": a stray "everything" or "open everything" must not open five tabs
_ALL = re.compile(r"(?:open |show me |pull up )?all (?:the )?(?:reports|dashboards)|show me everything")
_OPEN = re.compile(r"(?:open|go to|pull up)\s+(.+)")
_OPEN_SEARCH = re.compile(r"(?:open|go to)\s+(?:the\s+)?(.+?)\s+and\s+(?:search|look)(?:\s+for|\s+up)?\s+(.+)")
_SEARCH_ON = re.compile(r"search\s+(?!for\b)(.+?)\s+for\s+(.+)")
_LOOK_UP = re.compile(r"(?:look up|search for)\s+(.+)\s+on\s+(?:the\s+)?(.+)")
_GOOGLE = re.compile(r"google\s+(.+)")
_APP = re.compile(r".*\bapp\b.*")


class _MatchMixin:
    """`match`, `_match` and `_request` of `WebSkill`."""

    def match(self, text: str) -> tuple[str, str | None, int | None] | None:
        """(site key, query or None, screen or None) for a short whole command, else None."""
        t = _plain(text)
        if not t or len(t.split()) > MAX_QUERY_WORDS + 6:
            return None
        screen = None
        found = _ON_SCREEN.fullmatch(t)
        if found:  # "open the dashboard on screen 1"
            t, number = found.group(1), found.group(2)
            screen = int(number) if number.isdigit() else _NUMBER_WORDS[number]
        request = self._match(t)
        return None if request is None else (*request, screen)

    def _match(self, t: str) -> tuple[str, str | None] | None:
        if _ALL.fullmatch(t):
            return ALL_REPORTS, None
        found = _OPEN_SEARCH.fullmatch(t)
        if found:  # an unknown site is ours too: "I don't know that site yet."
            return self._request(found.group(1), found.group(2), unknown_ok=True)
        found = _OPEN.fullmatch(t)
        if found:
            target = found.group(1)
            # "open the office dashboard" names a site; "the" before any other name is just a word
            site = find_site(target) or find_site(re.sub(r"^the\s+", "", target))
            if _APP.fullmatch(target) or site is None:
                return None  # "open the Spotify app", "open Chrome": the apps skill or Claude
            return site.key, None
        found = _SEARCH_ON.fullmatch(t)
        if found:
            return self._request(found.group(1), found.group(2))
        found = _LOOK_UP.fullmatch(t)
        if found:
            return self._request(found.group(2), found.group(1))
        found = _GOOGLE.fullmatch(t)
        if found and find_site(t) is None:  # "google maps" alone is the site
            return self._request("google", found.group(1))
        return None

    @staticmethod
    def _request(site_words: str, query: str, unknown_ok: bool = False) -> tuple[str, str] | None:
        if not query or len(query.split()) > MAX_QUERY_WORDS or _APP.fullmatch(site_words):
            return None
        site = find_site(site_words)
        if site is None and site_words.strip() == "spotify":
            site = SITES["spotify"]  # "open Spotify" is the app, but "search Spotify for X" may use the web
        if site is None:
            return ("", query) if unknown_ok else None
        return site.key, query

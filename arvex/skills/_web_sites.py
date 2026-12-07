"""The web skill's fixed site table, its host allow-list and the URL checks. Split from web.py (#1748)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote, urlsplit

MAX_QUERY = 200  # characters of search words sent to a site; longer is cut
MAX_QUERY_WORDS = 8  # longest query the voice command takes; longer goes to Claude
TAB_GAP = 0.3  # seconds between default-browser tabs: a cold Chrome can lose back-to-back launches

UNKNOWN = "I don't know that site yet."
NO_CHROME = "I couldn't find Chrome, so I've opened it in your usual browser."
MAX_SCREEN = 9  # highest screen number the tool takes; the voice command says 1 to 9 too

_FILLER = re.compile(r"\b(?:hey|arvex|arvix|arvis|please|can you|could you|will you|would you|for me|now)\b")


@dataclass(frozen=True)
class Site:
    key: str  # youtube
    name: str  # YouTube (spoken)
    home: str  # https://www.youtube.com/
    search: str | None  # template with one {q}, or None when the site can't be searched
    aliases: tuple[str, ...] = ()  # other plain spoken names


SITES: dict[str, Site] = {s.key: s for s in (
    Site("youtube", "YouTube", "https://www.youtube.com/", "https://www.youtube.com/results?search_query={q}",
         ("you tube",)),
    Site("google", "Google", "https://www.google.com/", "https://www.google.com/search?q={q}"),
    Site("github", "GitHub", "https://github.com/", "https://github.com/search?q={q}", ("git hub",)),
    Site("github_notifications", "GitHub notifications", "https://github.com/notifications", None,
         ("github notifications", "my github notifications", "git hub notifications")),
    Site("gmail", "Gmail", "https://mail.google.com/", "https://mail.google.com/mail/u/0/#search/{q}",
         ("google mail", "my gmail", "my email")),
    Site("wikipedia", "Wikipedia", "https://en.wikipedia.org/", "https://en.wikipedia.org/w/index.php?search={q}",
         ("wiki",)),
    Site("amazon", "Amazon", "https://www.amazon.com/", "https://www.amazon.com/s?k={q}"),
    Site("reddit", "Reddit", "https://www.reddit.com/", "https://www.reddit.com/search/?q={q}"),
    Site("spotify", "Spotify", "https://open.spotify.com/", "https://open.spotify.com/search/{q}",
         ("spotify web", "spotify in the browser", "spotify on the web")),
    Site("maps", "Maps", "https://www.google.com/maps", "https://www.google.com/maps/search/{q}",
         ("google maps",)),
    Site("office_dashboard", "the office dashboard", "https://dilshan.example-tailnet.ts.net/office/", None,
         ("dashboard", "office dashboard")),
    Site("office_usage", "the office usage dashboard", "https://claude.ai/artifact/6RNfg32x9PXWhfhaLyoeWJ", None,
         ("usage", "office usage")),
    Site("bug_tracker", "the bug tracker", "https://dilshan.example-tailnet.ts.net/office/bugs/", None, ("bugs",)),
    Site("earnings_dashboard", "the earnings dashboard", "https://claude.ai/artifact/Myoi9W1MQhDcqJWvTnK8K6", None,
         ("earnings", "earnings dashboard", "money dashboard")),
    Site("repo", "the repo", "https://dilshan.example-tailnet.ts.net:8443/arvex/ARVEX/", None,
         ("repo", "the repo", "gitea")),
)}

# "Open all reports" opens these, in this order. A new dashboard is one `Site` line above plus one key here.
REPORTS: tuple[str, ...] = ("office_dashboard", "office_usage", "bug_tracker", "earnings_dashboard", "repo")
assert all(k in SITES for k in REPORTS)
ALL_REPORTS = "all_reports"  # a pseudo key for the tool enum and the gate, never in SITES
_ALL_SITE = Site(ALL_REPORTS, "the reports", "https://reports.invalid/", None)  # only its key and name reach the gate

# Written out on purpose: a new `Site` must not widen what may open without a reviewer seeing a line here.
_ALLOWED_HOSTS = frozenset({
    "www.youtube.com", "www.google.com", "github.com", "mail.google.com", "en.wikipedia.org", "www.amazon.com",
    "www.reddit.com", "open.spotify.com", "claude.ai", "dilshan.example-tailnet.ts.net",
})
_BY_NAME: dict[str, Site] = {}
for _site in SITES.values():
    for _n in (_site.key.replace("_", " "), _site.name.lower(), *_site.aliases):
        _BY_NAME[_n] = _site
del _BY_NAME["spotify"]  # bare "Spotify" is the desktop app (apps skill); only "spotify web" is ours


def _plain(text: str) -> str:
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return " ".join(_FILLER.sub(" ", t).split())


def find_site(spoken: str) -> Site | None:
    """The site with exactly this (plain) name or alias. No fuzzy guessing, no domains."""
    return _BY_NAME.get(_plain(spoken))


def build_url(site: Site, query: str | None) -> str:
    """The home page, or the search page with the words encoded. Raises ValueError if it can't be searched."""
    q = (query or "").strip()[:MAX_QUERY].strip()
    if not q:
        return site.home
    if site.search is None:
        raise ValueError("site has no search")
    return site.search.format(q=quote(q, safe=""))


def is_allowed(url: str) -> bool:
    """True only for an https address on a host of the table."""
    try:
        parts = urlsplit(url)
        return parts.scheme == "https" and parts.hostname in _ALLOWED_HOSTS and parts.username is None
    except ValueError:
        return False

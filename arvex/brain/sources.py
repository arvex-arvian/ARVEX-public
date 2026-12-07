"""The pages a reply used, for the face."""

from __future__ import annotations

import logging
from urllib.parse import urlparse

log = logging.getLogger("arvex.brain")  # one logger name for the whole package, as before

MAX_SOURCES = 5


class SourcesMixin:
    """Brain methods that note the pages a reply used."""

    def _collect_sources(self, content) -> None:
        """Note the pages a reply used and log failed searches. Result text is never spoken."""
        seen = {s["url"] for s in self.sources}
        for block in content:
            kind = getattr(block, "type", "")
            if kind == "web_fetch_tool_result":
                page = getattr(block, "content", None)
                url = str(getattr(page, "url", "") or "")
                if getattr(page, "type", "") != "web_fetch_result" or not url:
                    log.warning("Web fetch failed (%s)", getattr(page, "error_code", "unknown"))
                elif url not in seen and len(self.sources) < MAX_SOURCES:
                    seen.add(url)
                    site = (urlparse(url).hostname or "").removeprefix("www.")
                    doc = getattr(page, "content", None)
                    title = " ".join(str(getattr(doc, "title", "") or "").split())[:120]
                    self.sources.append({"title": title or site, "site": site, "url": url})
                continue
            if kind != "web_search_tool_result":
                continue
            results = getattr(block, "content", None)
            if not isinstance(results, list):
                log.warning("Web search failed (%s)", getattr(results, "error_code", "unknown"))
                continue
            for item in results:
                url = str(getattr(item, "url", "") or "")
                if not url or url in seen or len(self.sources) >= MAX_SOURCES:
                    continue
                seen.add(url)
                site = (urlparse(url).hostname or "").removeprefix("www.")
                title = " ".join(str(getattr(item, "title", "") or "").split())[:120]
                self.sources.append({"title": title or site, "site": site, "url": url})

    def public_sources(self) -> list[dict]:
        """Sources as the face gets them: title and site only."""
        return [{"title": s["title"], "site": s["site"]} for s in self.sources[:MAX_SOURCES]]

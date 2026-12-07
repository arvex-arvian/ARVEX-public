"""Bug watch push (#1905): sends this laptop's feed to the office server, over Tailscale only.

Run by bug_watch_feed.py after each round when ARVEX_WATCH_PUSH_URL is set (PRIVATE). The URL must be https on a
`.ts.net` name or a Tailscale address (100.64.0.0/10); anything else is refused, so the feed can't go to the LAN or the
internet. Standard library only, a 5 s timeout, and it never raises: when the server can't be reached the local file
stays and the next round tries again. One log line per outage. The body is allowlisted by bug_watch_privacy.
"""

from __future__ import annotations

import ipaddress
import json
import os
import sys
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bug_watch_privacy import clean_feed  # noqa: E402

TIMEOUT = 5.0
TAILNET = ipaddress.ip_network("100.64.0.0/10")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a redirect could lead off the tailnet


def tailnet_url(url: str) -> bool:
    """True for an https URL on a .ts.net name or a Tailscale IPv4 address, with no login part."""
    try:
        parts = urllib.parse.urlsplit(url)
        host, _ = parts.hostname, parts.port
    except ValueError:
        return False
    if parts.scheme != "https" or not host or parts.username or parts.password:
        return False
    if host.endswith(".ts.net"):
        return True
    try:
        return ipaddress.ip_address(host) in TAILNET
    except ValueError:
        return False


def _open(req, timeout):
    return urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout)


class Pusher:
    def __init__(self, url: str, host: str = "private", opener=_open, log=print) -> None:
        self.url, self.host, self._open, self._log = url, host, opener, log
        self.down = False

    def push(self, feed: dict) -> bool:
        """Send one feed. True when the server took it. Never raises."""
        reason = ""
        try:
            if not tailnet_url(self.url):
                raise ValueError("not a tailnet address")
            body = json.dumps(clean_feed(feed, self.host)).encode("utf-8")
            req = urllib.request.Request(self.url, data=body, method="POST",
                                         headers={"Content-Type": "application/json"})
            with self._open(req, TIMEOUT) as resp:
                ok = 200 <= getattr(resp, "status", 200) < 300
            if not ok:
                reason = "the server refused it"
        except Exception as exc:  # noqa: BLE001  the feed must never stop because the push failed
            ok, reason = False, type(exc).__name__
        if ok:
            if self.down:
                self._log("Watch push: the office server is reachable again")
            self.down = False
        elif not self.down:
            self.down = True  # said once per outage
            self._log(f"Watch push: not sent ({reason}); the feed stays local and I try again next round")
        return ok

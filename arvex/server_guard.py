"""The face server's guard: only 127.0.0.1 or localhost, and only the face's own Origin (#28, #1404).
Moved from server.py (#1729).
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from aiohttp import web
from yarl import URL

log = logging.getLogger("arvex.server")  # one logger name for the face server, as before

GUARD_HEADER = "X-ARVEX"  # a cross-site form or image request cannot set a custom header
LOOPBACK_NAMES = {"127.0.0.1", "localhost", "::1"}
# HQ on this PC (#923), served by C:\gitea\dashboard\serve.py: exact matches only, never a prefix
HQ_ORIGINS = {"http://127.0.0.1:8770", "http://localhost:8770"}
# (method, canonical route) that may answer a foreign Origin. Empty on purpose (#1404): the face's own pages
# fetch from the same origin, and Python callers send no Origin. Adding one needs the same edit in
# tests/test_route_guard.py, with its reason.
ORIGIN_EXEMPT: frozenset[tuple[str, str]] = frozenset()


def _parse_host(host: str | None) -> URL | None:
    if not host:
        return None
    try:
        url = URL(f"http://{host}")
    except ValueError:
        return None
    return url if url.host else None


def is_loopback_host(host: str | None) -> bool:
    url = _parse_host(host)
    return url is not None and url.host.lower() in LOOPBACK_NAMES


def is_allowed_origin(origin: str | None, host: str) -> bool:
    """Browsers send Origin on WebSocket upgrades; only the face page itself may connect."""
    if origin is None:
        return True  # a non-browser client on this PC (tests, curl)
    try:
        url = URL(origin)
    except ValueError:
        return False
    served = _parse_host(host)
    return (
        served is not None
        and url.scheme == "http"
        and (url.host or "").lower() == served.host.lower()
        and url.port == served.port
    )


def is_allowed_levels_origin(origin: str | None, host: str) -> bool:
    """The live levels feed may also be read by HQ's page on this PC; `/ws` keeps `is_allowed_origin`."""
    return is_allowed_origin(origin, host) or (origin is not None and origin.lower() in HQ_ORIGINS)


# (method, canonical route) -> the Origin rule the middleware uses instead of `is_allowed_origin`. Each rule
# still matches exact origins only. Adding one needs the same edit in tests/test_route_guard.py, with its reason.
ORIGIN_RULES: dict[tuple[str, str], Callable[[str | None, str], bool]] = {
    ("GET", "/levels"): is_allowed_levels_origin,
}


@web.middleware
async def loopback_only(request: web.Request, handler):
    # Rejecting foreign Host headers blocks DNS rebinding from a web page.
    if not is_loopback_host(request.host):
        raise web.HTTPForbidden(text="ARVEX only answers on 127.0.0.1 or localhost")
    # Every route by default, so a route added later can't forget it (#1404).
    route = request.match_info.route
    canonical = route.resource.canonical if route.resource is not None else ""
    allowed = ORIGIN_RULES.get((request.method, canonical), is_allowed_origin)
    if (request.method, canonical) not in ORIGIN_EXEMPT \
            and not allowed(request.headers.get("Origin"), request.host):
        log.warning("Refused a request to %s from origin %r", canonical or "an unknown route",
                    request.headers.get("Origin"))
        raise web.HTTPForbidden(text="Origin not allowed")
    return await handler(request)


def check_origin(request: web.Request) -> None:
    if not is_allowed_origin(request.headers.get("Origin"), request.host):
        log.warning("Refused a memory request from origin %r", request.headers.get("Origin"))
        raise web.HTTPForbidden(text="Origin not allowed")

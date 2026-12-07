"""Who may reach the phone server: the Host and Origin checks, the security headers and the bearer token.

Moved out of `phone.py` as they were (#1713). `make_guard` holds the `guard` middleware from `create_phone_app`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from aiohttp import web
from yarl import URL

from .phone_limits import BARE_HOST, TAILSCALE_SUFFIX, TOKEN_HEADER
from .server import LOOPBACK_NAMES


def _is_own_name(name: str, extra: str) -> bool:
    """With `extra` (ARVEX_PHONE_HOST) set, only that name: someone else's Tailscale Funnel site is also on
    *.ts.net (#1404). Without it, any *.ts.net name, as before."""
    if extra:
        return name == extra.lower()
    return name.endswith(TAILSCALE_SUFFIX)


def warn_about_phone_host(host_name: str, logger: logging.Logger) -> None:
    """Say at start when ARVEX_PHONE_HOST is blank or not a bare name. Both the phone server and the starter
    call it, because the starter runs while ARVEX is closed (#1404)."""
    if not host_name:
        logger.warning("ARVEX_PHONE_HOST is blank, so the iPhone app accepts any *.ts.net name. "
                       "Set it to this PC's Tailscale name to accept only that one.")
    elif not BARE_HOST.fullmatch(host_name):
        # Not loosened to match: the phone app answers this exact name only.
        logger.warning("ARVEX_PHONE_HOST should be a name only, like my-pc.tail1234.ts.net (no https:// or /). "
                       "The iPhone app refuses every other address until it is.")


def is_allowed_host(host: str | None, extra: str = "") -> bool:
    """This PC itself, or the PC's private Tailscale name. Anything else is DNS rebinding or a stranger."""
    if not host:
        return False
    try:
        name = (URL(f"http://{host}").host or "").lower()
    except ValueError:
        return False
    return name in LOOPBACK_NAMES or _is_own_name(name, extra)


def is_allowed_phone_origin(origin: str | None, extra: str = "") -> bool:
    if origin is None:
        return True  # not a browser (curl, tests); the token still decides
    try:
        url = URL(origin)
    except ValueError:
        return False
    host = (url.host or "").lower()
    if url.scheme == "https":
        return _is_own_name(host, extra)
    return url.scheme == "http" and host in LOOPBACK_NAMES  # trying it out on the PC itself


def bearer(request: web.Request) -> str | None:
    value = request.headers.get(TOKEN_HEADER, "")
    return value[7:].strip() if value.startswith("Bearer ") else None


def make_guard(host_name: str) -> Callable:
    """The phone app's middleware: the Host and Origin checks on every route, then the security headers."""

    @web.middleware
    async def guard(request: web.Request, handler):
        if not is_allowed_host(request.host, host_name):
            raise web.HTTPForbidden(text="Use ARVEX's Tailscale address")
        if not is_allowed_phone_origin(request.headers.get("Origin"), host_name):
            raise web.HTTPForbidden(text="Origin not allowed")
        response = await handler(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response

    return guard

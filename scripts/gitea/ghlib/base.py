"""Settings, errors and the HTTP transport."""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

VERSION = "gh-for-gitea 1.0"
TIMEOUT = 30  # seconds per HTTP call
PAGE = 50  # Gitea's default largest page
MAX_SCAN = 5000  # most items one filtered list reads before it stops


class GhError(Exception):
    """A failure to report on stderr; `code` is the exit code."""

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


class HttpError(GhError):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(f"HTTP {status}: {message}")
        self.status = status


# ---------------------------------------------------------------- transport


@dataclass
class Response:
    status: int
    headers: dict[str, str]
    body: bytes

    def json(self) -> Any:
        return json.loads(self.body.decode("utf-8")) if self.body.strip() else None


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """urllib would resend the token to wherever a redirect points; the API never needs one."""

    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


class Http:
    """The real transport: one HTTP call to <base>/api/v1/<path>."""

    def __init__(self, base: str, token: str) -> None:
        self.base = base
        self._token = token

    def request(self, method: str, path: str, query: dict[str, str] | None = None, body: Any = None) -> Response:
        url = f"{self.base}/{path.lstrip('/')}"
        if query:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(query)
        data = None if body is None else json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("Accept", "application/json")
        if data is not None:
            req.add_header("Content-Type", "application/json")
        if self._token:
            req.add_header("Authorization", f"token {self._token}")
        try:
            with _OPENER.open(req, timeout=TIMEOUT) as resp:
                return Response(resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read())
        except urllib.error.HTTPError as err:
            raw = err.read()
            try:
                message = json.loads(raw).get("message") or err.reason
            except (ValueError, AttributeError):
                message = err.reason
            raise HttpError(err.code, str(message)) from None
        except (urllib.error.URLError, OSError) as err:
            reason = getattr(err, "reason", err)
            raise GhError(f"could not reach {self.base}: {reason}") from None

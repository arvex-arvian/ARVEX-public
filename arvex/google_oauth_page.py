"""The sign-in's loopback redirect pieces: the PKCE challenge, the page it answers with and the redirect check.
Moved out of `google_oauth.py` (#1730)."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
from urllib.parse import parse_qs, urlsplit


def _challenge(verifier: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


_PAGE = (b"<!doctype html><meta charset=utf-8><title>ARVEX</title>"
         b"<p style='font:18px sans-serif'>%s</p>")


async def _respond(writer: asyncio.StreamWriter, status: str, message: bytes) -> None:
    body = _PAGE % message
    head = (f"HTTP/1.1 {status}\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {len(body)}\r\n"
            "Cache-Control: no-store\r\nConnection: close\r\n\r\n").encode("ascii")
    with contextlib.suppress(OSError, asyncio.TimeoutError):
        writer.write(head + body)
        await asyncio.wait_for(writer.drain(), 2.0)


def _redirect_params(head: bytes, port: int) -> dict[str, str] | None:
    """The query of a GET / to our own port, or None for anything else."""
    try:
        lines = head.decode("ascii").split("\r\n")
        method, target, _ = lines[0].split(" ", 2)
        host = next((ln.split(":", 1)[1].strip() for ln in lines[1:] if ln.lower().startswith("host:")), "")
    except (UnicodeDecodeError, ValueError, IndexError):
        return None
    if method != "GET" or host != f"127.0.0.1:{port}":  # the Host check stops DNS-rebinding pages
        return None
    parts = urlsplit(target)
    if parts.path != "/":
        return None
    return {k: v[0] for k, v in parse_qs(parts.query).items()}

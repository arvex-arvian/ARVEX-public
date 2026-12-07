"""Throwaway spike server for the iPhone home-screen page (#104).

Serves the files in this folder and one JSON endpoint, GET /api/ping. Standard library only,
bound to 127.0.0.1. Tailscale Serve (see README.md) provides the HTTPS. Never imported by arvex/.
"""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HOST = "127.0.0.1"
DEFAULT_PORT = 8767
HERE = Path(__file__).parent
PING = {"say": "hello"}

# Only these files are ever served, so no request can reach another path on disk.
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/index.html": ("index.html", "text/html; charset=utf-8"),
    "/manifest.json": ("manifest.json", "application/manifest+json"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
}


class Handler(BaseHTTPRequestHandler):
    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802 (http.server naming)
        path = self.path.split("?", 1)[0]
        if path == "/api/ping":
            self._send(200, json.dumps(PING).encode(), "application/json")
        elif path in FILES:
            name, content_type = FILES[path]
            self._send(200, (HERE / name).read_bytes(), content_type)
        else:
            self._send(404, b"not found", "text/plain; charset=utf-8")

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        pass


def make_server(port: int = DEFAULT_PORT) -> ThreadingHTTPServer:
    """Port 0 picks a free port. Always loopback."""
    return ThreadingHTTPServer((HOST, port), Handler)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_PORT
    server = make_server(port)
    print(f"Spike page on http://{HOST}:{server.server_address[1]} (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass

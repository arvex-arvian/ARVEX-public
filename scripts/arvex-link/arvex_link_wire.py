"""ARVEX link, the wire (#2000): its settings, the signed packets, the client's ask and the log. Every packet is UDP
over Tailscale, signed (HMAC-SHA256 with its own prefix, so a show packet is never accepted here nor the other way
round), at most 10 s old, its nonce accepted once, from the peer's address only. See arvex_link.py."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import socket
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG = HERE / "arvex_link.log"
PORT = 21411
SHOW_PORT = 21401
PREFIX = b"arvex-link-v1\n"
WINDOW_S = 10.0
MIN_KEY = 32
VERBS = ("open", "close", "status", "renew")  # renew: DILSHAN's ARVEX is still up (keepalive)
OPEN_AGAIN_S = 60.0  # a second "open" this soon never starts a second ARVEX
NO_WINDOW = 0x08000000
BREAKAWAY = 0x01000000  # ARVEX must not end with this helper's scheduled task
# Only these programs, and only with these words on their command line, are ever closed.
CLOSE_SCRIPT = (
    "Get-CimInstance Win32_Process | Where-Object { "
    "$_.Name -in 'python.exe','pythonw.exe' -and $_.CommandLine -match '-m arvex(\\s|\\.|$)|ARVEX screen' } | "
    "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue; $_.ProcessId }")


def stop_file() -> Path:
    """The file that ends the black at the click; the same rule as arvex/skills/_start_black.py."""
    return Path(os.environ.get("ARVEX_START_BLACK_STOP") or Path.home() / ".arvex_start_black.stop")


RUNNING_SCRIPT = (
    "@(Get-CimInstance Win32_Process | Where-Object { $_.Name -in 'python.exe','pythonw.exe' -and "
    "$_.CommandLine -match '-m arvex(\\s|$)' }).Count")


def log(msg: str) -> None:
    try:
        with LOG.open("a", encoding="utf-8") as f:
            f.write(time.strftime("%d %b %H:%M:%S ") + msg + "\n")
        if LOG.stat().st_size > 300_000:
            lines = LOG.read_text(encoding="utf-8").splitlines()[-300:]
            LOG.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except OSError:
        pass


def read_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        name, sep, value = line.partition("=")
        if sep and not name.lstrip().startswith("#"):
            out[name.strip()] = value.strip().strip("\"'")
    return out


def settings(path: Path) -> tuple[str, str, bytes]:
    env = read_env(path)
    bind, peer, key = (env.get(f"ARVEX_SHOW_{n}", "") for n in ("BIND", "PEER", "KEY"))
    if not bind or not peer or len(key) < MIN_KEY:
        raise SystemExit("ARVEX_SHOW_BIND, ARVEX_SHOW_PEER or ARVEX_SHOW_KEY is missing in " + str(path))
    return bind, peer, key.encode()


def seal(body: dict, key: bytes) -> bytes:
    text = json.dumps({**body, "ts": time.time(), "nonce": secrets.token_hex(12)})
    return json.dumps({"b": text, "s": hmac.new(key, PREFIX + text.encode(), hashlib.sha256).hexdigest()}).encode()


def unseal(data: bytes, key: bytes) -> dict | None:
    """The body of a packet that is signed and fresh; None for anything else."""
    try:
        outer = json.loads(data)
        text, sig = outer["b"], outer["s"]
        want = hmac.new(key, PREFIX + text.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig.encode(), want.encode()):
            return None
        body = json.loads(text)
        if abs(time.time() - float(body["ts"])) > WINDOW_S or not isinstance(body["nonce"], str):
            return None
        return body
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return None


def ask(verb: str, bind: str, target: str, key: bytes, port: int, timeout: float = 25.0) -> dict | None:
    """The server's signed answer to one request; None when none came."""
    packet = seal({"verb": verb}, key)
    nonce = json.loads(json.loads(packet)["b"])["nonce"]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind((bind, 0))
        for _ in range(2):  # UDP may drop one; the second copy has the same nonce, so it is never done twice
            s.sendto(packet, (target, port))
        end = time.monotonic() + timeout
        while (left := end - time.monotonic()) > 0:
            s.settimeout(left)
            try:
                data, addr = s.recvfrom(2048)
            except (TimeoutError, OSError):
                return None
            body = unseal(data, key) if addr[0] == target else None
            if body is not None and body.get("re") == nonce:
                return body
    return None

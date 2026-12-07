"""ARVEX link (#2000): lets DILSHAN open and close ARVEX on PRIVATE, also when ARVEX is closed here. Standard library.

    pythonw arvex_link.py serve               PRIVATE: always on, hidden (the task "ARVEX link" starts it at login)
    python  arvex_link.py open [--wait 60]    DILSHAN: open ARVEX on PRIVATE, and wait until its show link listens
    python  arvex_link.py close               DILSHAN: close ARVEX and its windows on PRIVATE
    python  arvex_link.py status              DILSHAN: is ARVEX listening there?
    pythonw arvex_link.py keepalive           DILSHAN: renew PRIVATE's lease while ARVEX runs here; then close it
    python  arvex_link.py open|close|status --local   the same on PRIVATE itself

The packets, the settings and the log are in arvex_link_wire.py: signed (HMAC-SHA256 with its own prefix), at most
10 s old, each nonce once, from the peer's tailnet address only; four words only, never a command from a packet, never
the desk or the lights, never the key in the log.

A crash or an update on DILSHAN must not leave PRIVATE open for good: once DILSHAN's `keepalive` has renewed a lease,
PRIVATE closes its ARVEX when no renewal comes for LEASE_S. A PRIVATE that was opened without a keepalive (an older
DILSHAN) keeps the old behaviour: it stays open until "close".
"""
from __future__ import annotations

import argparse
import os
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from arvex_link_keepalive import FIRST_S, RENEW_S, UNSURE_MAX, keepalive, running_here  # noqa: E402,F401
from arvex_link_pc import Arvex  # noqa: E402,F401 - sits next to this file
from arvex_link_wire import (  # noqa: E402,F401 - re-exported: the tests and DILSHAN's copy use these names
    BREAKAWAY,
    CLOSE_SCRIPT,
    HERE,
    NO_WINDOW,
    OPEN_AGAIN_S,
    PORT,
    RUNNING_SCRIPT,
    SHOW_PORT,
    VERBS,
    WINDOW_S,
    ask,  # noqa: E402,F401 - the client side
    log,
    seal,
    settings,
    unseal,
)

LEASE_S = 300.0  # PRIVATE closes when DILSHAN's keepalive has been silent this long
RETRY_S = 60.0  # a lease close that failed is tried again after this long


class Server:
    def __init__(self, peers: set[str], key: bytes, arvex: Arvex, clock=time.monotonic) -> None:
        self.peers, self.key, self.arvex, self._clock = peers, key, arvex, clock
        self.seen: dict[str, float] = {}
        self.lease_until: float | None = None  # set by "renew" only: DILSHAN's keepalive is watching its ARVEX

    def handle(self, data: bytes, ip: str) -> bytes | None:
        if ip not in self.peers or len(data) > 1024:
            return None
        body = unseal(data, self.key)
        if body is None or body.get("verb") not in VERBS:
            log(f"ignored a packet from {ip} (not signed, too old or an unknown word)")
            return None
        now = time.time()
        self.seen = {n: t for n, t in self.seen.items() if t > now}
        if body["nonce"] in self.seen:
            return None
        self.seen[body["nonce"]] = now + 2 * WINDOW_S
        verb = body["verb"]
        try:
            said = getattr(self, "_" + verb)()
        except Exception as exc:  # one bad request never ends the helper
            said = f"failed ({type(exc).__name__})"
        if verb not in ("status", "renew"):
            log(f"{verb} from {ip}: {said}")
        return seal({"re": body["nonce"], "said": said, "listening": self.arvex.listening()}, self.key)

    def _open(self) -> str:
        return self.arvex.open()

    def _close(self) -> str:
        self.lease_until = None
        return self.arvex.close()

    def _status(self) -> str:
        return "ok"

    def _renew(self) -> str:
        self.lease_until = self._clock() + LEASE_S
        return "renewed"

    def check_lease(self) -> str | None:
        """Close ARVEX here when DILSHAN's keepalive went quiet (a crash or an update there); what was done, or None."""
        if self.lease_until is None or self._clock() < self.lease_until:
            return None
        self.lease_until = None
        try:
            said = self.arvex.close()
        except Exception as exc:  # a slow WMI or a stop file that can't be written never ends the helper
            said = f"failed ({type(exc).__name__})"
            self.lease_until = self._clock() + RETRY_S  # tried again soon: a live mic is never left on for good
        log(f"no renewal from DILSHAN for {LEASE_S:.0f} s: {said}")
        return said


def serve(bind: str, peer: str, key: bytes, root: Path, port: int) -> None:
    """One helper per PC, only on the tailnet address. Waits for Tailscale; a port already taken ends this copy."""
    server = Server({peer, bind}, key, Arvex(root, bind))
    while True:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            sock.bind((bind, port))
            break
        except OSError as exc:
            sock.close()
            if getattr(exc, "winerror", 0) == 10048:
                log("another copy is running")
                return
            time.sleep(15)  # the tailnet address isn't up yet
    log(f"up, pid {os.getpid()}, listening on {bind}:{port}")
    sock.settimeout(15.0)  # wakes now and then to check DILSHAN's lease
    while True:
        server.check_lease()
        try:
            data, addr = sock.recvfrom(2048)
        except TimeoutError:
            continue
        except OSError:
            time.sleep(0.2)  # Windows reports a reply that found no listener here
            continue
        reply = server.handle(data, addr[0])
        if reply is not None:
            try:
                sock.sendto(reply, addr)
            except OSError:
                pass


def main(argv: list[str] | None = None) -> int:
    home = Path.home()
    p = argparse.ArgumentParser()
    p.add_argument("verb", choices=("serve", "keepalive", "open", "close", "status"))
    p.add_argument("--env", type=Path, default=home / "ARVEX" / ".env")
    p.add_argument("--root", type=Path, default=home / "ARVEX")
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--wait", type=float, default=0.0)
    p.add_argument("--local", action="store_true")
    a = p.parse_args(argv)
    bind, peer, key = settings(a.env)
    if a.verb == "serve":
        serve(bind, peer, key, a.root, a.port)
        return 0
    target = bind if a.local else peer
    if a.verb == "keepalive":
        print("PRIVATE: " + keepalive(running_here, lambda verb: ask(verb, bind, target, key, a.port, 5.0)))
        return 0
    got = ask(a.verb, bind, target, key, a.port)
    if got is None:
        print("PRIVATE didn't answer")
        return 1
    state = "up" if got["listening"] else "not up yet" if a.verb == "open" else "down"
    print(f"PRIVATE: {got['said']}, ARVEX is {state}")
    if a.verb != "open" or a.wait <= 0:
        return 0
    end = time.monotonic() + a.wait
    while not got["listening"] and time.monotonic() < end:
        time.sleep(1.0)
        got = ask("status", bind, target, key, a.port, 3.0) or got
    print("PRIVATE: ARVEX is up" if got["listening"] else "PRIVATE: ARVEX isn't up yet")
    return 0 if got["listening"] else 2


if __name__ == "__main__":
    sys.exit(main())

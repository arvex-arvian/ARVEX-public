"""Try the muscle-signal switch with no hardware (#2191): a fake sensor board and a listener that prints gestures.

    python scripts/emg_switch_try.py listen            # ARVEX_EMG_* from the environment; Ctrl+C stops it
    python scripts/emg_switch_try.py send double       # a fake board: rest, a double clench, rest
    python scripts/emg_switch_try.py send single|twitch|all [--to 127.0.0.1] [--port 21420]

Both read the key from ARVEX_EMG_KEY and never print it. `send` goes to ARVEX_EMG_BIND (or --to), which must be a
home-network or loopback address; for a test on one PC, set ARVEX_EMG_BIND and ARVEX_EMG_SENSOR to 127.0.0.1.
The fake board's boot counter is the clock in seconds, so wait a second between two `send` runs.
"""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import os
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arvex.emg_listener import listener_from_env  # noqa: E402
from arvex.emg_wire import DEFAULT_PORT, MIN_KEY, home_address, seal  # noqa: E402

PER_PACKET = 10  # 10 samples a packet, 10 packets a second
SHAPES = {
    "single": [(0.1, 1.0), (0.8, 0.3), (0.1, 1.5)],
    "double": [(0.1, 1.0), (0.8, 0.25), (0.1, 0.2), (0.8, 0.25), (0.1, 1.5)],
    "twitch": [(0.1, 1.0), (0.9, 0.05), (0.1, 1.5)],  # too short: never a gesture
}
SHAPES["all"] = SHAPES["twitch"] + SHAPES["single"] + SHAPES["double"]


def samples(shape: list[tuple[float, float]]) -> list[float]:
    return [level for level, seconds in shape for _ in range(round(seconds * 100))]


def packets(levels: list[float], key: bytes, boot: int) -> list[bytes]:
    return [seal(boot, n, levels[i:i + PER_PACKET], key) for n, i in enumerate(range(0, len(levels), PER_PACKET))]


def send(shape: str, to: str, port: int, key: bytes, pace: float = 0.1) -> int:
    out = packets(samples(SHAPES[shape]), key, int(time.time()))  # the clock stands in for the board's boot counter
    family = socket.AF_INET6 if ipaddress.ip_address(to).version == 6 else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        for packet in out:
            sock.sendto(packet, (to, port))
            time.sleep(pace)
    return len(out)


async def listen() -> int:
    # Memory only: the fake board's clock-based boot ids must never land in ARVEX's saved stream state.
    listener = listener_from_env(lambda g: print(f"gesture: {g}", flush=True), state_path=None)
    if listener is None:
        print("The switch is off or a setting is wrong (see the log line above); set ARVEX_EMG_SWITCH=on.")
        return 1
    await listener.start()
    print("Listening. Ctrl+C stops.", flush=True)
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        listener.stop()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("listen")
    s = sub.add_parser("send")
    s.add_argument("shape", choices=sorted(SHAPES))
    s.add_argument("--to", default=os.environ.get("ARVEX_EMG_BIND", "127.0.0.1"))
    s.add_argument("--port", type=int, default=int(os.environ.get("ARVEX_EMG_PORT") or DEFAULT_PORT))
    args = ap.parse_args(argv)
    if args.cmd == "listen":
        try:
            return asyncio.run(listen())
        except KeyboardInterrupt:
            return 0
    key = os.environ.get("ARVEX_EMG_KEY", "").strip()
    if len(key) < MIN_KEY:
        print(f"Set ARVEX_EMG_KEY ({MIN_KEY} characters or more) first.")
        return 1
    if not home_address(args.to):
        print("--to must be a home-network or loopback address.")
        return 1
    n = send(args.shape, args.to, args.port, key.encode("utf-8"))
    print(f"Sent {n} packets ({args.shape}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())

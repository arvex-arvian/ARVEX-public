"""The signed packets from the muscle-signal sensor board to the PC (#2191, after #1933). Pure code: no socket here.

The ESP32 sends its envelope (0..1, about 100 samples a second) in small batches. A packet is ASCII text
`<boot>:<seq>:<level>,<level>,...|<hex HMAC-SHA256>`, the MAC taken over `arvex-emg-v1\\n` plus everything before
the `|`, with the shared `ARVEX_EMG_KEY`. `boot` is a counter the board keeps in its flash (ESP32 NVS) and raises by
one each time it powers on (it has no clock); `seq` counts its packets from 0. `open_packet` drops a packet at the
first check it fails, in this order: too big, not from the sensor, bad shape, bad signature, a boot below the
current one, a seq not above the last one, bad levels. Only signed packets with a higher boot start a new boot, so
nobody without the key can reset the stream, and a recorded packet from an earlier boot never locks out the live
one. `StreamState` saves the boot and a seq a little ahead of the last one in the git-ignored `data/` folder, so
recorded packets stay dropped after ARVEX restarts too. The key is never logged or spoken.

Off by default: with `ARVEX_EMG_SWITCH` blank there are no settings and no socket. The listener binds only to the
one address in `ARVEX_EMG_BIND` (this PC's home-network or loopback address, never `0.0.0.0`) and takes packets only
from `ARVEX_EMG_SENSOR`.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .emg_switch import Levels

PREFIX = b"arvex-emg-v1\n"
MAX_PACKET = 512
MAX_LEVELS = 25  # a quarter second at 100 a second
MIN_KEY = 32
DEFAULT_PORT = 21420
DEFAULT_LEVELS = Levels(on=0.5, off=0.3)  # until the per-person calibration step (#1933 "Next")
SEQ_AHEAD = 100  # the saved seq runs this far ahead (10 s of packets): one write every 10 s, not 10 a second
STATE_PATH = Path(__file__).resolve().parent.parent / "data" / "emg_stream.json"

log = logging.getLogger("arvex.emg_switch")


@dataclass(frozen=True)
class EmgSettings:
    bind: str
    sensor: str
    port: int
    levels: Levels
    key: bytes = field(repr=False)


def home_address(address: str) -> bool:
    """A private (home network) or loopback address: never unspecified (`0.0.0.0`), multicast or public."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return (ip.is_private or ip.is_loopback) and not (ip.is_unspecified or ip.is_multicast or ip.is_link_local)


def _same_form(address: str) -> str:
    """One spelling per address (`FD00:0::10` is `fd00::10`), the one the socket reports a sender in."""
    return str(ipaddress.ip_address(address))


def emg_settings(env: Mapping[str, str]) -> tuple[EmgSettings | None, str]:
    """The listener's settings, or None and the reason naming the setting (blank reason: the switch is off)."""
    if env.get("ARVEX_EMG_SWITCH", "").strip().lower() not in ("on", "1", "true", "yes"):
        return None, ""
    bind, sensor = env.get("ARVEX_EMG_BIND", "").strip(), env.get("ARVEX_EMG_SENSOR", "").strip()
    for name, value in (("ARVEX_EMG_BIND", bind), ("ARVEX_EMG_SENSOR", sensor)):
        if not home_address(value):
            return None, f"{name} is not a home-network or loopback address"
    key = env.get("ARVEX_EMG_KEY", "").strip()
    if len(key) < MIN_KEY:
        return None, f"ARVEX_EMG_KEY is not set ({MIN_KEY} characters or more)"
    raw_port = env.get("ARVEX_EMG_PORT", "").strip()
    port = int(raw_port) if raw_port.isdecimal() else (DEFAULT_PORT if not raw_port else 0)
    if not 1024 <= port <= 65535:
        return None, "ARVEX_EMG_PORT is not a port number (1024-65535)"
    levels = _levels(env.get("ARVEX_EMG_LEVELS", "").strip())
    if levels is None:
        return None, "ARVEX_EMG_LEVELS must be two numbers, on then off, with 0 < off < on <= 1"
    return EmgSettings(_same_form(bind), _same_form(sensor), port, levels, key.encode("utf-8")), ""


def _levels(raw: str) -> Levels | None:
    if not raw:
        return DEFAULT_LEVELS
    try:
        on, off = (float(x) for x in raw.split(","))
    except ValueError:
        return None
    return Levels(on, off) if 0 < off < on <= 1 else None


def mac(text: bytes, key: bytes) -> str:
    return hmac.new(key, PREFIX + text, hashlib.sha256).hexdigest()


def seal(boot: int, seq: int, levels: list[float], key: bytes) -> bytes:
    """One packet, as the board sends it (the fake sender and the tests use this)."""
    text = f"{boot}:{seq}:{','.join(f'{x:.3f}' for x in levels)}".encode("ascii")
    return text + b"|" + mac(text, key).encode("ascii")


class StreamState:
    """The board's current boot and last seq, saved to `path` (None: memory only) so they outlast a restart.

    The file holds a seq `SEQ_AHEAD` above the last one, so after a restart the live board's next few seconds of
    packets drop as "old seq" too, but no recorded packet gets in. A missing or unreadable file starts fresh.
    """

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.boot = -1
        self.seq = -1
        self._saved_seq = -1
        self._load()

    def accept(self, boot: int, seq: int) -> str:
        """"" for a packet that moves the stream on, "new boot" for the first of a boot, else why it is dropped."""
        if boot < self.boot:
            return "old boot"
        if boot == self.boot:
            if seq <= self.seq:
                return "old seq"
            self.seq = seq
            if seq > self._saved_seq:
                self._save()
            return ""
        self.boot, self.seq = boot, seq
        self._save()
        return "new boot"

    def _load(self) -> None:
        if self.path is None or not self.path.is_file():
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            boot, seq = data["boot"], data["seq"]
        except (OSError, ValueError, TypeError, KeyError):
            boot = seq = None
        if type(boot) is not int or type(seq) is not int:
            log.warning("EMG switch: the saved stream state in %s can't be read; starting fresh.", self.path.name)
            return
        self.boot, self.seq = boot, seq
        self._saved_seq = seq

    def _save(self) -> None:
        self._saved_seq = self.seq + SEQ_AHEAD
        if self.path is None:
            return
        tmp = self.path.with_name(self.path.name + ".tmp")
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"boot": self.boot, "seq": self._saved_seq}), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("EMG switch: couldn't save the stream state (%s); old packets are only dropped until ARVEX "
                        "restarts.", type(exc).__name__)


def open_packet(data: bytes, sender: str, cfg: EmgSettings, state: StreamState) -> tuple[list[float] | None, str]:
    """The levels of a good packet and "" (or "new boot"), or None and why it was dropped."""
    if len(data) > MAX_PACKET:
        return None, "too big"
    if sender != cfg.sensor:
        return None, "wrong sender"
    try:
        text, sig = data.split(b"|")
        raw_boot, raw_seq, raw_levels = text.decode("ascii").split(":")
        boot, seq = int(raw_boot), int(raw_seq)
        levels = [float(x) for x in raw_levels.split(",")]
    except (ValueError, UnicodeDecodeError):
        return None, "bad shape"
    if not hmac.compare_digest(sig, mac(text, cfg.key).encode("ascii")):
        return None, "bad signature"
    if not (raw_boot.isdecimal() and len(raw_boot) <= 10 and raw_seq.isdecimal() and 0 < len(levels) <= MAX_LEVELS):
        return None, "bad shape"
    why = state.accept(boot, seq)
    if why not in ("", "new boot"):
        return None, why
    if not all(math.isfinite(x) and 0.0 <= x <= 1.0 for x in levels):
        return None, "bad levels"
    return levels, why

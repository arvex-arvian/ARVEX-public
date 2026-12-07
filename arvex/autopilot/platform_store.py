"""`data/autopilot/platforms.json` for the round-3 platforms' check (#1090).

Moved out of `platforms.py` (#1735); `from arvex.autopilot.platforms import PlatformStore` still works.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import threading
from pathlib import Path

from .platform_rules import PENDING_KEEP, PLATFORMS, SEEN_KEEP, Kind

log = logging.getLogger(__name__)

_LOCK = threading.Lock()  # one writer at a time across every PlatformStore (the job and the voice commands)


def _empty() -> dict:
    return {"day": "", "ran": "", "counts": {}, "seen": [], "pending": [], "off": []}


class PlatformStore:
    """`data/autopilot/platforms.json`. Every change reads the file, changes it and writes it back atomically
    under one lock, so the job and a voice command never undo each other. A broken file starts empty."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> dict:
        data = _empty()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return data
        except (OSError, ValueError) as exc:
            log.warning("The platform check file can't be read (%s); starting a new one.", type(exc).__name__)
            return data
        if not isinstance(raw, dict):
            return data
        for key in ("day", "ran"):
            data[key] = raw[key] if isinstance(raw.get(key), str) else ""
        counts = raw.get("counts")
        if isinstance(counts, dict):
            data["counts"] = {k: {f: v for f, v in c.items() if isinstance(v, int) and v > 0}
                              for k, c in counts.items() if k in PLATFORMS and isinstance(c, dict)}
        for key in ("seen", "pending", "off"):
            value = raw.get(key)
            data[key] = [str(i) for i in value] if isinstance(value, list) else []
        data["off"] = [k for k in data["off"] if k in PLATFORMS]
        return data

    def _write(self, data: dict) -> None:
        data["seen"] = data["seen"][-SEEN_KEEP:]
        data["pending"] = data["pending"][-PENDING_KEEP:]
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, self.path)

    @staticmethod
    def _roll(data: dict, day: dt.date) -> None:
        if data["day"] != day.isoformat():
            data["day"], data["counts"] = day.isoformat(), {}

    @staticmethod
    def _add(data: dict, platform: str, what: str, n: int = 1) -> None:
        counts = data["counts"].setdefault(platform, {})
        counts[what] = counts.get(what, 0) + n

    def seen(self, mail_id: str) -> bool:
        return mail_id in self.load()["seen"]

    def pending(self, mail_id: str) -> bool:
        return mail_id in self.load()["pending"]

    def mark(self, day: dt.date, mail_id: str, platform: str | None, kind: Kind, drafted: bool = False) -> None:
        """Handle one mail. A sale counts once. A message counts once when first found and stays pending
        until it has a draft (`drafted=True`), so a failed draft is tried again but never counted twice."""
        with _LOCK:
            data = self.load()
            self._roll(data, day)
            if mail_id in data["seen"]:
                return
            if platform is not None and kind == "message" and mail_id not in data["pending"]:
                self._add(data, platform, "messages")
            if platform is not None and kind == "sale":
                self._add(data, platform, "sales")
            if kind == "message" and not drafted:
                if mail_id not in data["pending"]:
                    data["pending"].append(mail_id)
            else:
                if platform is not None and drafted:
                    self._add(data, platform, "drafts")
                data["pending"] = [i for i in data["pending"] if i != mail_id]
                data["seen"].append(mail_id)
            self._write(data)

    def ran(self, day: dt.date) -> None:
        """A check finished today (even with nothing new), so "nothing new" is true and not a guess."""
        with _LOCK:
            data = self.load()
            self._roll(data, day)
            data["ran"] = day.isoformat()
            self._write(data)

    def today(self, day: dt.date) -> dict[str, dict[str, int]]:
        """Today's counts per platform; empty when the counts are from another day."""
        data = self.load()
        return data["counts"] if data["day"] == day.isoformat() else {}

    def ran_today(self, day: dt.date) -> bool:
        return self.load()["ran"] == day.isoformat()

    def off(self) -> set[str]:
        return set(self.load()["off"])

    def set_off(self, platform: str, off: bool) -> bool:
        """Switch a platform off or on. False when it already was."""
        with _LOCK:
            data = self.load()
            if (platform in data["off"]) == off:
                return False
            data["off"] = [k for k in data["off"] if k != platform] + ([platform] if off else [])
            self._write(data)
            return True

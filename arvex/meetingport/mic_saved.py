"""MicGuard's put-back and its saved file (`data/meetingport.json`), so a crash while covered can be undone (#1473).

Moved out of `mic.py` (#1739) as a base class of `MicGuard`; `mic.py` imports `_strings` back.
"""

from __future__ import annotations

import json
import logging
import os

log = logging.getLogger("arvex.meetingport.mic")  # the logger name from before the split


class _SavedMutes:
    """`MicGuard`'s unmute and save helpers. Uses its mixer, apps, saved_path, _apps and _endpoints."""

    def _put_back(self) -> bool:
        ok = True
        if self._apps:
            try:
                now = dict(self.mixer.app_sessions(self.apps))
                for key in self._apps:
                    if now.get(key):  # still there and still muted; a closed session needs nothing
                        self.mixer.set_app_mute(key, False)
            except Exception as exc:  # noqa: BLE001
                ok = False
                log.warning("Meetingport: couldn't unmute the browser's mic (%s)", type(exc).__name__)
        if self._endpoints:
            try:
                now = dict(self.mixer.endpoints())
                for device in self._endpoints:
                    if now.get(device):
                        self.mixer.set_endpoint_mute(device, False)
            except Exception as exc:  # noqa: BLE001
                ok = False
                log.warning("Meetingport: couldn't unmute the mic (%s)", type(exc).__name__)
        if ok:
            self._apps, self._endpoints = [], []
        self._save()  # a failed put-back stays saved, so the next start tries again
        return ok

    def _read(self) -> dict:
        if self.saved_path is None or not self.saved_path.is_file():
            return {}
        try:
            data = json.loads(self.saved_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            log.warning("Meetingport: %s can't be read; ignoring it.", self.saved_path.name)
            return {}
        return data if isinstance(data, dict) else {}

    def _save(self) -> None:
        if self.saved_path is None:
            return
        tmp = self.saved_path.with_name(self.saved_path.name + ".tmp")
        try:
            self.saved_path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(json.dumps({"apps": self._apps, "endpoints": self._endpoints}), encoding="utf-8")
            os.replace(tmp, self.saved_path)
        except OSError as exc:
            log.warning("Meetingport: couldn't save the mic state (%s)", type(exc).__name__)


def _strings(raw: object) -> list[str]:
    return [item for item in raw if isinstance(item, str)] if isinstance(raw, list) else []

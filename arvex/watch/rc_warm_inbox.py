"""DILSHAN's side of the keep-warm beat route (#1121): what the phone server's `POST /api/rc/beat` needs.

Split out of `rc_warm.py` (#1765), which re-exports `BeatInbox`.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from pathlib import Path

from .office_state import save_atomic
from .rc_warm_beat import FUTURE_SLACK, MAX_BEAT_BYTES, REMOTE, Beat, beat_dict, parse_beat, read_beats, read_setting
from .runner_report import REPORT_FILE, parse_runner, save_report


@dataclass
class BeatInbox:
    """What the phone server's `POST /api/rc/beat` needs. Holds the token's hash only. No token: the route is off."""

    beats_path: Path
    setting_path: Path
    token_sha256: str = ""

    @classmethod
    def with_token(cls, beats_path: Path, setting_path: Path, token: str) -> BeatInbox:
        token = token.strip()
        return cls(beats_path, setting_path, hashlib.sha256(token.encode()).hexdigest() if token else "")

    @property
    def enabled(self) -> bool:
        return bool(self.token_sha256)

    def token_ok(self, token: str | None) -> bool:
        if not self.enabled or not token:
            return False
        return hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), self.token_sha256)

    def accept(self, raw: bytes, now: datetime) -> Beat | None:
        """The posted beat if it is a whole, plausible beat from a laptop in REMOTE, else None."""
        if len(raw) > MAX_BEAT_BYTES:
            return None
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeDecodeError):
            return None
        runner = data.pop("runner", None) if isinstance(data, dict) else None  # optional (#1665)
        beat = parse_beat(data)
        if beat is None or beat.laptop not in REMOTE or beat.at - now >= FUTURE_SLACK:
            return None
        return replace(beat, runner=parse_runner(runner, now))  # a bad runner field is dropped, the beat still counts

    def save(self, beat: Beat, now: datetime | None = None) -> None:
        """Keep the newest beat per laptop, and its runner pause report (#1665). Raises OSError."""
        beats = read_beats(self.beats_path)  # the beat is saved first; the report write may still fail after it
        beats[beat.laptop] = beat
        save_atomic(self.beats_path, json.dumps({"v": 1, "beats": {k: beat_dict(b) for k, b in beats.items()}}))
        save_report(self.beats_path.with_name(REPORT_FILE), beat.laptop, beat.runner, now or datetime.now(timezone.utc))

    def reply(self) -> dict[str, str]:
        """The voice switch only: each laptop's own .env stays its own."""
        return {"keepwarm": "off" if read_setting(self.setting_path) is False else "on"}

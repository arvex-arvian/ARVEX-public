"""Screenshots for the paired phone, in memory only (#115), split from phone_quick.py (#1734).

`arvex.phone_quick` re-exports every name here.
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable

SHOT_SECONDS = 60.0
SHOTS_TOTAL = 3


class ShotStore:
    """Screenshots for the phone, in memory only. One per token (a new one replaces it), three in all, each
    gone `SHOT_SECONDS` after it was taken. Keys are token hashes, never tokens."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, seconds: float = SHOT_SECONDS,
                 limit: int = SHOTS_TOTAL) -> None:
        self.clock = clock
        self.seconds = seconds
        self.limit = limit
        self._shots: dict[str, tuple[str, bytes, float]] = {}  # token hash -> (id, jpeg, taken at)

    def put(self, token_sha256: str, jpeg: bytes) -> str:
        self._expire()
        self._shots.pop(token_sha256, None)
        while len(self._shots) >= self.limit:
            oldest = min(self._shots, key=lambda k: self._shots[k][2])
            del self._shots[oldest]
        shot_id = secrets.token_urlsafe(16)
        self._shots[token_sha256] = (shot_id, jpeg, self.clock())
        return shot_id

    def get(self, token_sha256: str, shot_id: str) -> bytes | None:
        self._expire()
        entry = self._shots.get(token_sha256)
        if entry is None or not secrets.compare_digest(entry[0], shot_id):
            return None
        return entry[1]

    def clear(self) -> None:
        self._shots.clear()

    def __len__(self) -> int:
        self._expire()
        return len(self._shots)

    def _expire(self) -> None:
        now = self.clock()
        for key in [k for k, (_, _, at) in self._shots.items() if now - at >= self.seconds]:
            del self._shots[key]

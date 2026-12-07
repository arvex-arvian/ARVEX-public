"""The voice lock's modes, small records and task helper (#253), moved out of speakergate.py (#1733).

Import these names from `arvex.speakergate`, which re-exports them.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import numpy as np

ENROLLED = "enrolled"
ANYONE = "anyone"
MODES = (ENROLLED, ANYONE)


@dataclass(frozen=True)
class GateConfig:
    mode: str = ANYONE  # ARVEX_LISTEN_TO, resolved by main.py
    threshold: float = 0.40  # ARVEX_VOICE_MATCH_THRESHOLD, cosine; a placeholder until tuned on the PC
    media_threshold: float = 0.55  # ARVEX_VOICE_MATCH_THRESHOLD_MEDIA, used while the PC is playing sound


@dataclass(frozen=True)
class Ignored:
    at: float  # unix seconds
    score: float
    media: bool


@dataclass(frozen=True)
class _Scored:
    vector: np.ndarray | None
    score: float | None  # best cosine over the enrolled profiles; None = no profile to compare with
    seconds: float = 0.0  # time spent scoring, without speech to text


def _consume(task: asyncio.Task) -> None:
    """Mark an abandoned check's outcome as seen, so it never logs 'never retrieved'."""
    if not task.cancelled():
        task.exception()

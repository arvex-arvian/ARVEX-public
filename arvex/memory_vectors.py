"""Small pure helpers for `memory_embed` (#34): vector closeness and the "this PC only" address check."""

from __future__ import annotations

import math
from urllib.parse import urlsplit

THIS_PC = {"127.0.0.1", "localhost", "::1"}

Vector = list[float]


def cosine(a: Vector, b: Vector) -> float:
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def is_this_pc(url: str) -> bool:
    """True only for a plain http URL whose host is this PC (no user part, so no `127.0.0.1@elsewhere`)."""
    try:
        parts = urlsplit(url)
        return parts.scheme == "http" and parts.hostname in THIS_PC and parts.username is None
    except ValueError:
        return False

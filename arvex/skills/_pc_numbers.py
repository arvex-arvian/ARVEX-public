"""The PC skill's words and numbers: spoken percents, clamping and the new level for up, down or set (#1748)."""

from __future__ import annotations

from ._pc_text import STEP

# --- words and numbers ---------------------------------------------------------------------

_ONES = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
         "sixteen seventeen eighteen nineteen").split()
_TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def say_number(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + (f"-{_ONES[n % 10]}" if n % 10 else "")
    return "one hundred"


def _clamp(n: int) -> int:
    return max(0, min(100, n))


def _percent(args: dict) -> int | None:
    try:
        return round(float(args["percent"]))
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _new_level(args: dict, current: int, step: int = STEP) -> int | None:
    """The new level for up, down or set; None when 'set' has no usable number. `step` is the default move."""
    action = str(args.get("action", "")).lower()
    n = _percent(args)
    if action == "set":
        return None if n is None else _clamp(n)
    step = step if n is None or n <= 0 else n
    return _clamp(current + (step if action == "up" else -step))

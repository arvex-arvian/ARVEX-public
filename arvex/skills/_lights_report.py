"""What ARVEX says for "find the lights" / "lights status" (#2059): one short line per controller, problems first.

No addresses or MACs are spoken; those are in the log. With one controller it is "the lights", with several each
is named by its zones ("The desk front and monitors lights", "The desk front, monitors and 5 more lights").
"""

from __future__ import annotations

from ._lights_base import (
    FIND_ALL_USUAL,
    FIND_MISSING,
    FIND_MISSING_NO_SEARCH,
    FIND_MOVED,
    FIND_NO_MAC,
    FIND_NONE_HAVE_MAC,
    FIND_REST_FINE,
    FIND_TOO_MANY,
    FIND_USUAL,
    FIND_WRONG,
    Zone,
    join_names,
)
from ._lights_find import Found

MAX_PROBLEMS = 2  # problem lines spoken; the rest are counted
_ORDER = {"wrong_device": 0, "missing": 1, "moved": 2}


def who(zones: tuple[Zone, ...] | list[Zone], only_one: bool) -> str:
    """ "The lights" for the only controller, else "The <zones> lights" (two named, then "and N more")."""
    if only_one:
        return "The lights"
    names = [z.name.replace("_", " ") for z in zones]
    if len(names) > 3:
        names = names[:2] + [f"{len(names) - 2} more"]
    return "The " + join_names(names) + " lights"


def _problem(found: Found, only_one: bool, search: bool) -> str:
    name = who(found.zones, only_one)
    lower = name[0].lower() + name[1:]
    if found.how == "wrong_device":
        return FIND_WRONG.format(whose=lower + "'")
    if found.how == "missing":
        return FIND_MISSING.format(who_lower=lower) if search else FIND_MISSING_NO_SEARCH.format(who=name)
    return FIND_MOVED.format(who=name)


def find_reply(results: list[Found], zones: dict[str, Zone], search: bool) -> str:
    """The spoken answer for `check_all`'s results; `zones` is every zone, with or without a MAC."""
    no_mac = [z for z in zones.values() if z.mac is None]
    if not results:
        return FIND_NONE_HAVE_MAC
    controllers = len(results) + len({z.host for z in no_mac})
    only_one = controllers == 1
    problems = sorted((f for f in results if f.how != "usual"), key=lambda f: _ORDER[f.how])
    usual = [f for f in results if f.how == "usual"]
    lines = [_problem(f, only_one, search) for f in problems[:MAX_PROBLEMS]]
    if len(problems) > MAX_PROBLEMS:
        lines.append(FIND_TOO_MANY.format(n=len(problems) - MAX_PROBLEMS))
    if usual and problems:
        lines.append(FIND_REST_FINE)
    elif usual:
        lines.append(FIND_USUAL.format(who=who([z for f in usual for z in f.zones], only_one)) if no_mac
                     else FIND_ALL_USUAL)
    if no_mac:
        lines.append(FIND_NO_MAC.format(zones=join_names([z.name.replace("_", " ") for z in no_mac])))
    return " ".join(lines)

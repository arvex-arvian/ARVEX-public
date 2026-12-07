"""The room show's route (#1719 part C1): `config/room-show/screens.json`, read and checked, and which of its
screens this PC has. Shared by ARVEX (`SandScreens`) and the overlay child (`_sand_main`). Pure code.

The repo copy holds only `screens` and `shows`: no follower or WLED address (those stay on the PCs). A screen is
this PC's when the monitor has the same size and its top-left is within `MATCH_PX` of the one in the file.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Any, Protocol

from ..config import PROJECT_ROOT
from ._sand_model import SandModel

log = logging.getLogger("arvex.room_show")

ROUTE_FILE = PROJECT_ROOT / "config" / "room-show" / "screens.json"
HOSTS = ("private", "dilshan")
MATCH_PX = 40  # how far a monitor's top-left may be from the file's and still be that screen
MAX_ROUTE_BYTES = 1_000_000
Rect = tuple[int, int, int, int]  # x, y, width, height in desktop pixels


class MonitorLike(Protocol):
    x: int
    y: int
    width: int
    height: int


def load_route(path: Path = ROUTE_FILE) -> dict[str, Any] | None:
    """The route, or None (with one log line saying why) when it is missing, too big, broken or incomplete."""
    try:
        if path.stat().st_size > MAX_ROUTE_BYTES:
            log.warning("Room show: the route file is too big, so the screens are skipped")
            return None
        cfg = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        log.info("Room show: no route file at config/room-show/screens.json, so the screens are skipped")
        return None
    except ValueError:
        log.warning("Room show: the route file is not valid JSON, so the screens are skipped")
        return None
    problem = _problem(cfg)
    if problem:
        log.warning("Room show: the route file %s, so the screens are skipped", problem)
        return None
    return cfg


def _problem(cfg: Any) -> str:
    if not isinstance(cfg, dict) or not isinstance(cfg.get("screens"), list) or not isinstance(cfg.get("shows"), dict):
        return "has no screens or shows"
    ids = set()
    for s in cfg["screens"]:
        if not isinstance(s, dict) or s.get("host") not in HOSTS or not isinstance(s.get("id"), str) \
                or not all(isinstance(s.get(k), int) for k in ("x", "y", "w", "h")) or s["w"] <= 0 or s["h"] <= 0:
            return "has a broken screen"
        ids.add(s["id"])
    wake, sleep = cfg["shows"].get("wake"), cfg["shows"].get("sleep")
    if not isinstance(wake, dict) or not isinstance(wake.get("path"), list) or not wake["path"]:
        return "has no wake path"
    if not isinstance(sleep, dict) or sleep.get("reverse_of") != "wake":
        return "has no sleep show"
    for seg in wake["path"]:
        if not isinstance(seg, dict) or seg.get("screen") not in ids or not _number(seg.get("dur")) \
                or not isinstance(seg.get("pts"), list) or len(seg["pts"]) < 2 \
                or not all(isinstance(p, list) and len(p) == 2 and all(map(_number, p)) for p in seg["pts"]):
            return "has a broken path step"
    if wake.get("face") not in ids or wake.get("solo_face", wake["face"]) not in ids:
        return "names a face screen it doesn't have"
    return ""


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0


def _matches(screen: dict[str, Any], m: MonitorLike) -> bool:
    return (screen["w"], screen["h"]) == (m.width, m.height) \
        and abs(screen["x"] - m.x) <= MATCH_PX and abs(screen["y"] - m.y) <= MATCH_PX


def pick_host(cfg: dict[str, Any], monitors: Iterable[MonitorLike]) -> str | None:
    """The host whose screens best match this PC's monitors; None when none match or it's a tie."""
    mons = list(monitors)
    score = {h: sum(1 for s in cfg["screens"] if s["host"] == h and any(_matches(s, m) for m in mons))
             for h in HOSTS}
    best = max(score.values())
    winners = [h for h, n in score.items() if n == best]
    return winners[0] if best > 0 and len(winners) == 1 else None


def local_screens(cfg: dict[str, Any], host: str, monitors: Iterable[MonitorLike]) -> dict[str, Rect]:
    """This PC's route screens and the monitor each one is on. Screens of the other host, and ones whose monitor
    isn't plugged in (or has moved), are left out: never drawn in the wrong place."""
    mons = list(monitors)
    found: dict[str, Rect] = {}
    used: set[Rect] = set()
    for s in cfg["screens"]:
        if s["host"] != host:
            continue
        for m in mons:
            rect = (m.x, m.y, m.width, m.height)
            if rect not in used and _matches(s, m):
                found[s["id"]] = rect
                used.add(rect)
                break
    return found


def show_model(cfg: dict[str, Any], show: str, local: Iterable[str], joined: bool) -> SandModel:
    """The one place a show's timeline is chosen; ARVEX (`SandScreens.play`) and the child both call it. Joined play
    (both laptops, part C2) builds the same whole route on both PCs with the face on the show's face screen, so
    their timelines match and each draws only its own screens. Solo keeps only this PC's screens (part C1)."""
    if joined:  # the wake's face screen for sleep too: sleep has none of its own (`reverse_of`), and both PCs agree
        return SandModel(cfg, show, cfg["shows"]["wake"]["face"], None)
    here = set(local)
    return SandModel(cfg, show, face_for(cfg, here), here)


def face_for(cfg: dict[str, Any], local: Iterable[str]) -> str | None:
    """Where the face forms: the show's face screen if it is on this PC, else its solo face if that is, else
    nowhere (the sand still plays on this PC's screens)."""
    here = set(local)
    wake = cfg["shows"]["wake"]
    for sid in (wake.get("face"), wake.get("solo_face")):
        if sid in here:
            return sid
    return None

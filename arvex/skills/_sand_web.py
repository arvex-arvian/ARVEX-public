"""The room show's sand drawn by ARVEX's own windows (#1976): the same stream as ARVEX's startup sand.

Before this, the show drew its sand in a Tk overlay ported from the prototype (`_sand_main`), so it looked unlike
ARVEX's own sand (`web/stream.js`). Now the show turns its timeline into one sweep for this PC: the route's points
on this PC's screens, in desktop pixels, from when the sand reaches this PC's first screen to when it leaves its
last. ARVEX's side screens (`web/screen.js`) pick a new sweep up from `/health` and draw their part, the same way
they do on waking; the face gets its own short part through the show's face cue, as before.
"""

from __future__ import annotations

from collections.abc import Mapping

from ._sand_model import SandModel

Rect = tuple[int, int, int, int]


def web_sweep(model: SandModel, local: Mapping[str, Rect], start_at_ms: int) -> dict | None:
    """The sweep for this PC's side screens, or None when no segment of the show is on this PC's screens."""
    segs = [s for s in model.segs if s["screen"] in local]
    if not segs:
        return None
    route: list[list[int]] = []
    for seg in segs:
        x, y, w, h = local[seg["screen"]]
        for fx, fy in seg["pts"]:
            point = [round(x + fx * w), round(y + fy * h)]
            if not route or route[-1] != point:
                route.append(point)
    if len(route) < 2:
        return None
    start, end = segs[0]["t0"], segs[-1]["t1"]
    return {"route": route, "from": start_at_ms + round(start * 1000), "to": start_at_ms + round(end * 1000)}

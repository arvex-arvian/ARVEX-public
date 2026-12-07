"""The sand show's timeline (#1719 part C1), ported from the imported screen runner (v2.2).

Pure code: where the head of the sand stream is at time t, how far the ARVEX face has formed, and when the sand
reaches the face. ARVEX uses it to time the face (`SandScreens.play`) and the overlay child draws from it, so both
agree. No windows, no network.
"""

from __future__ import annotations

from typing import Any

OVERRUN_S = 4.0  # the child never runs longer than the show plus this (its watchdog); the leader counts on it too
LEAD_S, TRAIL_S = 0.3, 1.0  # a screen's window shows this long before its first sand and after its last (grains)


def clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def ease(t: float) -> float:
    t = clamp(t)
    return t * t * (3 - 2 * t)


def catmull(pts: list[list[float]], u: float) -> tuple[float, float]:
    """A smooth point along the polyline `pts` (fractions of a screen) at u in 0..1."""
    n = len(pts) - 1
    if n < 1:
        return pts[0][0], pts[0][1]
    f = clamp(u) * n
    i = min(int(f), n - 1)
    k = f - i
    p0, p1, p2, p3 = pts[max(i - 1, 0)], pts[i], pts[i + 1], pts[min(i + 2, n)]

    def c(a: float, b: float, cc: float, d: float) -> float:
        return 0.5 * (2 * b + (-a + cc) * k + (2 * a - 5 * b + 4 * cc - d) * k * k + (-a + 3 * b - 3 * cc + d) * k ** 3)

    return c(p0[0], p1[0], p2[0], p3[0]), c(p0[1], p1[1], p2[1], p3[1])


class SandModel:
    """The wake or sleep show as a timeline. `face` is the screen the face forms on (None: no face on this PC).
    `local` keeps only the segments on those screens (solo play), so the sand doesn't wait on screens it can't
    see; the face segment moves to `face`, or is dropped when there is none."""

    def __init__(self, cfg: dict[str, Any], kind: str, face: str | None, local: set[str] | None = None) -> None:
        show = cfg["shows"][kind]
        reverse = "reverse_of" in show
        base = cfg["shows"][show["reverse_of"]] if reverse else show
        self.kind = kind
        self.face = face
        segs = [dict(s) for s in base["path"]]
        if local is not None:
            segs = [s for s in segs if (s.get("face") and face) or (not s.get("face") and s["screen"] in local)]
        for s in segs:
            if s.get("face") and face:
                s["screen"] = face
        if face is None:
            segs = [s for s in segs if not s.get("face")]
        speed = float(show.get("speed", 1.0))
        if reverse:
            segs = [dict(s, pts=list(reversed(s["pts"]))) for s in reversed(segs)]
        self.gather = float(base.get("gather", 1.4))
        self.hold = float(show.get("hold", base.get("hold", 0.5)))
        self.flash_len = float(base.get("flash", 0.4))
        self.brk = float(show.get("break", 1.0))
        self.tail = float(show.get("tail", 0.3))
        t = (self.hold + self.brk) if reverse and face else 0.0
        self.t_travel0 = t
        for s in segs:
            s["t0"] = t
            t += float(s["dur"]) / speed
            s["t1"] = t
        self.segs = segs
        self.t_travel1 = t
        if reverse:
            self.total = t + self.tail
            self.t_hold = self.t_flash = self.total
        else:
            self.t_hold = t + (self.gather if face else 0.0)
            self.t_flash = self.t_hold + (self.hold if face else 0.0)
            self.total = self.t_flash + (self.flash_len if face else self.tail)

    @property
    def face_at(self) -> float:
        """Seconds into the show when the sand reaches the face (wake), 0.0 when there is no face to time."""
        return self.t_travel1 if self.kind == "wake" and self.face else 0.0

    def span(self, sid: str) -> tuple[float, float] | None:
        """When `sid`'s overlay window is up: from `LEAD_S` before its first sand to `TRAIL_S` after its last, so
        every other display shows the normal ARVEX background while the sand is elsewhere. On wake the face screen
        stays up to the end; on sleep it is up from the start (the face is there at once) until its sand has left.
        None: no sand on it, never shown."""
        times = [(s["t0"], s["t1"]) for s in self.segs if s["screen"] == sid]
        if sid == self.face and self.kind != "wake":
            return 0.0, (times[-1][1] + TRAIL_S if times else self.total)
        if sid == self.face:
            return (times[0][0] if times else self.t_travel1) - LEAD_S, self.total
        if not times:
            return None
        return times[0][0] - LEAD_S, times[-1][1] + TRAIL_S

    def head(self, t: float) -> tuple[str, float, float] | None:
        """The screen the stream's head is on and where, as fractions of that screen; None between runs."""
        for s in self.segs:
            if s["t0"] <= t < s["t1"]:
                x, y = catmull(s["pts"], (t - s["t0"]) / (s["t1"] - s["t0"]))
                return s["screen"], x, y
        return None

    def k(self, t: float) -> float:
        """How formed the face is, 0 (sand) to 1 (face)."""
        if not self.face:
            return 0.0
        if self.kind == "wake":
            return ease((t - self.t_travel1) / self.gather) if t >= self.t_travel1 else 0.0
        if t < self.hold:
            return 1.0
        return 1.0 - ease((t - self.hold) / self.brk)

    def flash(self, t: float) -> float:
        if self.kind != "wake" or not self.face or t < self.t_flash:
            return 0.0
        return clamp(1.0 - (t - self.t_flash) / self.flash_len)

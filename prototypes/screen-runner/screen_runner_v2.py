"""Running man 2 (v2.2): a neon cartoon runs, climbs, swings and leaps across all your screens, on a black stage.
v2.2 also plays the ARVEX wake / sleep show (--show wake|sleep): a gold sand stream across all screens that forms the
ARVEX face, a cyan loading bar on the light strip and, only when asked (--desk m4|m1), one tap on the desk.

One self-contained file (plus screens.json beside it). Python 3.10+, tkinter and nothing else; mss is used only for
screenshots (--shots), and numpy is not needed.

What it does
- Every monitor of this PC goes opaque black, and the man is drawn on top. Esc quits at any time; create
  screen_runner_v2.stop to end it from outside. Everything is closed again at the end.
- The whole run is one shared path across the list of screens in screens.json. Each PC draws only its own
  screens, so the man leaves one PC and arrives on the other at the right moment.
- --role leader (default) sends a UDP start packet, with a start time and a heartbeat, to the follower PC and also
  drives the WLED lights (a lime comet behind whichever screen he is on). --role follower waits for that packet
  and only draws. If no follower answers within 4 s, the leader plays the shorter solo path on its own screens.

Run:   python screen_runner_v2.py                (leader on PRIVATE)
       python screen_runner_v2.py --role follower  (on DILSHAN, start it first; it loops: after every show it waits for
                                                    the next one, and only the stop file ends it. --loop is the default)
Other options: --host private|dilshan, --no-lights, --solo, --shots 5,10,20 (needs mss), --wled-test
               --show wake|sleep  [--face TOP]  [--desk m4|m1]   (the desk is OFF unless --desk is given)
"""
# ruff: noqa: E501
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import random
import socket
import sys
import threading
import time
import tkinter as tk
from collections import deque
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "screens.json"
LOG_FILE = Path(os.environ.get("RUNNER_LOG", str(HERE / "screen_runner_v2.log")))
STOP_FILE = HERE / "screen_runner_v2.stop"
VERSION = "2.2"
SHOT_DIR = HERE / "runner_shots2"

T_GO = 3.6                  # seconds of countdown before he starts running
GLOW_OUT, GLOW_MID, CORE = "#0b4d5a", "#27c8e0", "#fff7c2"
SCARF_COL = "#ff4d6d"
ROPE_COL = "#ffb347"


def log(msg: str) -> None:
    with LOG_FILE.open("a", encoding="utf-8") as f:
        f.write(time.strftime("%H:%M:%S ") + msg + "\n")


def clamp(v: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, v))


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def ease(t: float) -> float:
    t = clamp(t)
    return t * t * (3 - 2 * t)


def mix(c1: str, c2: str, k: float) -> str:
    k = clamp(k)
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#{:02x}{:02x}{:02x}".format(*(int(lerp(x, y, k)) for x, y in zip(a, b, strict=True)))


# --- monitors (no extra packages: plain Windows calls) -----------------------------------------------------
def fine_timer() -> None:
    """Ask Windows for 1 ms timers, so a 60 fps loop is not rounded to 15.6 ms steps."""
    try:
        ctypes.windll.winmm.timeBeginPeriod(1)
    except (AttributeError, OSError):
        pass


def set_dpi_aware() -> None:
    fine_timer()
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except (AttributeError, OSError):
            pass


def monitors() -> list[tuple[int, int, int, int]]:
    """(x, y, w, h) of every monitor in desktop coordinates."""
    out: list[tuple[int, int, int, int]] = []
    proc_type = ctypes.WINFUNCTYPE(wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM)

    def cb(_m, _dc, rect, _lp):  # noqa: ANN001
        r = rect.contents
        out.append((r.left, r.top, r.right - r.left, r.bottom - r.top))
        return True

    ctypes.windll.user32.EnumDisplayMonitors(None, None, proc_type(cb), 0)
    return out


# --- the shared world path -------------------------------------------------------------------------------
@dataclass
class St:
    """Where the man is at one moment. x, y are his feet in the local pixels of `screen`."""

    screen: str
    x: float
    y: float
    face: int = -1
    pose: str = "stand"
    phase: float = 0.0
    sx: float = 1.0
    sy: float = 1.0
    rot: float = 0.0
    rope: tuple[float, float, float, float] | None = None
    vx: float = 0.0
    vy: float = 0.0
    on: bool = True


class Model:
    """The path from screens.json as a timeline. Every PC builds the same one, so they always agree."""

    G = 2600.0

    def __init__(self, cfg: dict, path: list[dict]) -> None:
        self.scr = {s["id"]: s for s in cfg["screens"]}
        self.segs: list[dict] = []
        self.landings: list[dict] = []
        self.platforms: list[dict] = []
        self.crates: list[dict] = []
        self.fireworks: list[dict] = []
        t = T_GO
        cur: tuple[str, float, float] | None = None
        face = -1
        for spec in path:
            kind = spec["do"]
            seg: dict = {"kind": kind, "t0": t, "spec": spec}
            if kind == "run":
                sc = self.scr[spec["screen"]]
                p1 = (sc["id"], spec["to"][0] * sc["w"], spec["to"][1] * sc["h"])
                if cur is None or cur[0] != sc["id"]:
                    f = spec.get("from", [0.9, 0.9])
                    cur = (sc["id"], f[0] * sc["w"], f[1] * sc["h"])
                seg.update(p0=cur, p1=p1, dur=spec["dur"])
                face = -1 if p1[1] < cur[1] else 1
                for u in spec.get("crates", []):
                    self.crates.append({"screen": sc["id"], "x": lerp(cur[1], p1[1], u), "y": p1[2]})
                cur = p1
            elif kind == "jump":
                sc2 = self.scr[spec["to_screen"]]
                p1 = (sc2["id"], spec["to"][0] * sc2["w"], spec["to"][1] * sc2["h"])
                dx, dy = spec["dir"]
                n = math.hypot(dx, dy) or 1.0
                d = (dx / n, dy / n)
                seg.update(p0=cur, p1=p1, dur=spec["dur"], dir=d)
                if cur[0] != p1[0]:
                    sc1 = self.scr[cur[0]]
                    te = self.ray(sc1, cur[1], cur[2], d[0], d[1]) + 80
                    seg["exit"] = (cur[1] + d[0] * te, cur[2] + d[1] * te)
                    te2 = self.ray(sc2, p1[1], p1[2], -d[0], -d[1]) + 80
                    seg["entry"] = (p1[1] - d[0] * te2, p1[2] - d[1] * te2)
                    l1 = math.hypot(seg["exit"][0] - cur[1], seg["exit"][1] - cur[2])
                    l2 = math.hypot(p1[1] - seg["entry"][0], p1[2] - seg["entry"][1])
                    seg["split"] = l1 / max(l1 + l2, 1.0)
                if d[0]:
                    face = 1 if d[0] > 0 else -1
                self.landings.append({"t": t + spec["dur"], "screen": p1[0], "x": p1[1], "y": p1[2], "big": True,
                                      "plat": None})
                cur = p1
            elif kind == "climb":
                sc = self.scr[spec["screen"]]
                pts = [(p[0] * sc["w"], p[1] * sc["h"]) for p in spec["platforms"]]
                hop, rest = spec.get("hop", 0.9), spec.get("rest", 0.3)
                seg.update(p0=cur, pts=pts, hop=hop, rest=rest, dur=len(pts) * (hop + rest))
                prev = cur
                for i, (px, py) in enumerate(pts):
                    tl = t + (i + 1) * (hop + rest)
                    self.landings.append({"t": tl, "screen": sc["id"], "x": px, "y": py, "big": True, "plat": len(self.platforms)})
                    self.platforms.append({"screen": sc["id"], "x": px, "y": py, "w": 230, "t_show": t - 0.6,
                                           "t_end": t + seg["dur"] + 2.5})
                    prev = (sc["id"], px, py)
                cur = prev
            elif kind == "swing":
                sc = self.scr[spec["screen"]]
                ax, ay = spec["anchor"][0] * sc["w"], spec["anchor"][1] * sc["h"]
                length = spec["len"] * sc["h"]
                th = math.radians(spec.get("theta0", 55))
                om = 0.0
                steps = int(spec["dur"] * 240) + 2
                table = []
                for _ in range(steps):
                    table.append(th)
                    om += (-(self.G / length) * math.sin(th) - 0.12 * om) / 240
                    th += om / 240
                seg.update(p0=cur, anchor=(ax, ay), length=length, table=table, dur=spec["dur"],
                           grab=spec.get("grab", 0.5), sc=sc["id"])
                hang = self.hang_len(sc)
                a = table[-1]
                cur = (sc["id"], ax + (length + hang) * math.sin(a), ay + (length + hang) * math.cos(a))
                seg["p1"] = cur
                face = -1 if table[-1] < table[0] else 1
            elif kind == "finale":
                sc = self.scr[spec["screen"]]
                seg.update(p0=cur, dur=spec["dur"])
                rng = random.Random(11)
                names = list(self.scr)
                n = int(spec["dur"] / 0.33)
                for i in range(n):
                    tt = t + 0.9 + i * 0.33
                    if tt > t + spec["dur"] - 0.4:
                        break
                    s2 = self.scr[names[i % len(names)]] if i % 3 else sc
                    self.fireworks.append({"t": tt, "screen": s2["id"], "x": rng.uniform(0.15, 0.85) * s2["w"],
                                           "y": rng.uniform(0.12, 0.5) * s2["h"], "seed": 100 + i})
            seg["face"] = face
            seg["t1"] = t + seg["dur"]
            t = seg["t1"]
            self.segs.append(seg)
        self.total = t + 1.2
        self.fin_t0 = next((s["t0"] for s in self.segs if s["kind"] == "finale"), t)

    @staticmethod
    def ray(sc: dict, x: float, y: float, dx: float, dy: float) -> float:
        tx = (sc["w"] - x) / dx if dx > 0 else (x / -dx if dx < 0 else 1e9)
        ty = (sc["h"] - y) / dy if dy > 0 else (y / -dy if dy < 0 else 1e9)
        return min(tx, ty)

    @staticmethod
    def scale_of(sc: dict) -> float:
        return 1.7 * clamp(min(sc["w"], sc["h"]) / 1080, 0.9, 1.4)

    def hang_len(self, sc: dict) -> float:
        return 150 * self.scale_of(sc)

    def stride(self, sc: dict) -> float:
        return 150 * self.scale_of(sc)

    # --- the man at time t ---------------------------------------------------------------------------------
    def state(self, t: float) -> St:
        first = self.segs[0]
        if t < T_GO:
            sc, x, y = first["p0"] if first["p0"] else (first["spec"]["screen"], 0, 0)
            bob = abs(math.sin(t * 5)) * 4
            return St(sc, x, y - bob, face=-1, pose="ready", phase=t)
        seg = self.segs[-1]
        for s in self.segs:
            if t < s["t1"]:
                seg = s
                break
        u = clamp((t - seg["t0"]) / max(seg["dur"], 1e-6))
        kind = seg["kind"]
        face = seg["face"]
        if kind == "run":
            _, x0, y0 = seg["p0"]
            _, x1, y1 = seg["p1"]
            sc = self.scr[seg["p1"][0]]
            x, y = lerp(x0, x1, u), lerp(y0, y1, u)
            dist = abs(x - x0)
            st = St(seg["p1"][0], x, y, face=face, pose="run", phase=dist / self.stride(sc) * 2 * math.pi,
                    vx=(x1 - x0) / seg["dur"], vy=0.0)
            for c in self.crates:
                if c["screen"] == st.screen and abs(x - c["x"]) < 130:
                    v = (x - (c["x"] - face * -130)) / 260 * -face if False else 0.5 + (c["x"] - x) * face / 260
                    st.y -= math.sin(clamp(v) * math.pi) * 150 * self.scale_of(sc) / 1.4
                    st.pose, st.phase = "jump", clamp(v)
            st.sx, st.sy = self.squash(st, t)
            return st
        if kind == "jump":
            sp = seg["spec"]
            d = seg["dir"]
            h = sp.get("height", 120)
            perp = (d[1], -d[0])
            if perp[1] > 0 or (perp[1] == 0 and perp[0] < 0):
                perp = (-perp[0], -perp[1])
            arc = h * 4 * u * (1 - u)
            flip = sp.get("flip")
            _, x0, y0 = seg["p0"]
            s1, s2 = seg["p0"][0], seg["p1"][0]
            if s1 == s2:
                x = lerp(x0, seg["p1"][1], u) + perp[0] * arc
                y = lerp(y0, seg["p1"][2], u) + perp[1] * arc
                screen = s1
            else:
                split = seg["split"]
                if u < split:
                    k = u / max(split, 1e-6)
                    x = lerp(x0, seg["exit"][0], k) + perp[0] * arc
                    y = lerp(y0, seg["exit"][1], k) + perp[1] * arc
                    screen = s1
                else:
                    k = (u - split) / max(1 - split, 1e-6)
                    x = lerp(seg["entry"][0], seg["p1"][1], k) + perp[0] * arc
                    y = lerp(seg["entry"][1], seg["p1"][2], k) + perp[1] * arc
                    screen = s2
            st = St(screen, x, y, face=face, pose="jump", phase=u)
            st.vx, st.vy = d[0] * 900, d[1] * 900
            st.sy = 1 + 0.16 * math.sin(u * math.pi)
            st.sx = 1 - 0.08 * math.sin(u * math.pi)
            if flip:
                st.rot = 2 * math.pi * ease(u) * (1 if face > 0 else -1)
            st.sx, st.sy = st.sx * self.squash(st, t)[0], st.sy * self.squash(st, t)[1]
            return st
        if kind == "climb":
            sc = self.scr[seg["spec"]["screen"]]
            slot = seg["hop"] + seg["rest"]
            i = min(int((t - seg["t0"]) / slot), len(seg["pts"]) - 1)
            local = (t - seg["t0"]) - i * slot
            prev = seg["p0"][1:] if i == 0 else seg["pts"][i - 1]
            nxt = seg["pts"][i]
            f = 1 if nxt[0] > prev[0] else -1
            if local < seg["rest"]:
                st = St(sc["id"], prev[0], prev[1], face=f, pose="crouch", phase=local / seg["rest"])
            else:
                v = (local - seg["rest"]) / seg["hop"]
                x = lerp(prev[0], nxt[0], ease(v))
                y = lerp(prev[1], nxt[1], ease(v)) - math.sin(v * math.pi) * 160
                st = St(sc["id"], x, y, face=f, pose="jump", phase=v)
                st.sy = 1 + 0.16 * math.sin(v * math.pi)
                st.sx = 1 - 0.08 * math.sin(v * math.pi)
                if i % 2 == 1:
                    st.rot = 2 * math.pi * ease(v) * f
            sx2, sy2 = self.squash(st, t)
            st.sx, st.sy = st.sx * sx2, st.sy * sy2
            return st
        if kind == "swing":
            sc = self.scr[seg["sc"]]
            tt = t - seg["t0"]
            th = seg["table"][min(int(tt * 240), len(seg["table"]) - 1)]
            ax, ay = seg["anchor"]
            hand = (ax + seg["length"] * math.sin(th), ay + seg["length"] * math.cos(th))
            hang = self.hang_len(sc)
            feet = (hand[0] + hang * math.sin(th), hand[1] + hang * math.cos(th))
            if tt < seg["grab"]:
                g = ease(tt / seg["grab"])
                _, x0, y0 = seg["p0"]
                x = lerp(x0, feet[0], g)
                y = lerp(y0, feet[1], g) - math.sin(g * math.pi) * 120
                st = St(sc["id"], x, y, face=face, pose="jump", phase=g,
                        rope=(ax, ay, hand[0], hand[1]))
                return st
            return St(sc["id"], feet[0], feet[1], face=face, pose="hang", phase=th, rope=(ax, ay, hand[0], hand[1]),
                      rot=0.0)
        # finale
        sc, x, y = seg["p0"]
        tt = t - seg["t0"]
        if tt < 1.0:
            pose, ph = "stand", tt
        elif tt < 4.0:
            pose, ph = "wave", tt
        elif tt < 5.6:
            pose, ph = "bow", (tt - 4.0) / 1.6
        else:
            pose, ph = "cheer", tt
        st = St(sc, x, y, face=-1, pose=pose, phase=ph)
        st.sx, st.sy = self.squash(st, t)
        return st

    def squash(self, st: St, t: float) -> tuple[float, float]:
        for lan in self.landings:
            age = t - lan["t"]
            if 0 <= age < 0.3 and lan["screen"] == st.screen:
                k = 1 - age / 0.3
                return 1 + 0.26 * k, 1 - 0.30 * k
        return 1.0, 1.0


# --- the character ------------------------------------------------------------------------------------------
HEAD_R, NECK, TORSO, UARM, FARM, THIGH, SHIN = 17, 6, 54, 30, 28, 40, 42


def limb(px: float, py: float, a1: float, l1: float, a2: float, l2: float, f: int) -> tuple:
    k1 = math.radians(a1)
    k2 = math.radians(a2)
    kx, ky = px + f * math.sin(k1) * l1, py + math.cos(k1) * l1
    return (kx, ky), (kx + f * math.sin(k2) * l2, ky + math.cos(k2) * l2)


def build_man(st: St, S: float, t: float) -> dict:
    f = st.face
    p = st.pose
    ph = st.phase
    lean, bob = 4.0, 0.0
    armA, armB = (20.0, 50.0), (-20.0, 40.0)       # (upper arm angle, forearm angle)
    legA, legB = (8.0, 8.0), (-8.0, -8.0)
    mouth = "smile"
    if p == "run":
        s, c = math.sin(ph), math.cos(ph)
        lean, bob = 16.0, 6.0 * math.cos(2 * ph)
        flexA, flexB = 12 + 78 * max(0.0, c), 12 + 78 * max(0.0, -c)
        legA = (44 * s, 44 * s - flexA)
        legB = (-44 * s, -44 * s - flexB)
        armA = (-55 * s, -55 * s + 85)
        armB = (55 * s, 55 * s + 85)
        mouth = "open"
    elif p == "jump":
        lean = 10.0
        legA, legB = (62.0, 10.0), (-12.0, -70.0)
        armA, armB = (150.0, 165.0), (125.0, 150.0)
        mouth = "open"
    elif p == "crouch":
        lean, bob = 24.0, 20.0 * S
        legA, legB = (70.0, -20.0), (50.0, -30.0)
        armA, armB = (-35.0, -10.0), (-20.0, 0.0)
    elif p == "hang":
        lean = 0.0
        sw = math.degrees(ph) * 0.2
        armA, armB = (180.0, 180.0), (176.0, 176.0)
        legA, legB = (10.0 + sw, 24.0 + sw), (-6.0 + sw, 14.0 + sw)
        mouth = "open"
    elif p == "wave":
        w = math.sin(ph * 9)
        armA, armB = (168 + 14 * w, 150 + 40 * w), (-18.0, 20.0)
        lean = -2.0
    elif p == "bow":
        lean = 72 * math.sin(ph * math.pi)
        armA, armB = (25 * ph, 25.0), (-15.0, 10.0)
    elif p == "cheer":
        w = math.sin(ph * 7)
        armA, armB = (160 + 10 * w, 170.0), (-160 - 10 * w, -170.0)
        bob = 10.0 * abs(math.sin(ph * 4))
        mouth = "open"
    elif p == "ready":
        lean, bob = 12.0, 0.0
        legA, legB = (30.0, 0.0), (-26.0, -26.0)
        armA, armB = (-40.0, 50.0), (40.0, 80.0)
    x0, y0 = st.x, st.y
    hip = (x0, y0 - (THIGH + SHIN) * S * 0.98 + bob * (S / 1.4))
    if p == "hang":
        hip = (x0, y0 - (THIGH + SHIN) * S * 0.92)
    lr = math.radians(lean)
    sh = (hip[0] + f * math.sin(lr) * TORSO * S, hip[1] - math.cos(lr) * TORSO * S)
    head = (sh[0] + f * math.sin(lr * 0.7) * (NECK + HEAD_R) * S, sh[1] - math.cos(lr * 0.7) * (NECK + HEAD_R) * S)
    kA, fA = limb(hip[0], hip[1], legA[0], THIGH * S, legA[1], SHIN * S, f)
    kB, fB = limb(hip[0], hip[1], legB[0], THIGH * S, legB[1], SHIN * S, f)
    eA, hA = limb(sh[0], sh[1], armA[0], UARM * S, armA[1], FARM * S, f)
    eB, hB = limb(sh[0], sh[1], armB[0], UARM * S, armB[1], FARM * S, f)
    lines = [[hip, sh], [hip, kB, fB], [sh, eB, hB], [hip, kA, fA], [sh, eA, hA]]   # far limbs first
    return {"lines": lines, "head": head, "neck": sh, "hip": hip, "mouth": mouth, "r": HEAD_R * S}


def xform(pts: list[tuple[float, float]], st: St, pivot: tuple[float, float]) -> list[tuple[float, float]]:
    c, s = math.cos(st.rot), math.sin(st.rot)
    out = []
    for x, y in pts:
        x = st.x + (x - st.x) * st.sx
        y = st.y + (y - st.y) * st.sy
        dx, dy = x - pivot[0], y - pivot[1]
        out.append((pivot[0] + dx * c - dy * s, pivot[1] + dx * s + dy * c))
    return out


# --- one stage window per monitor ---------------------------------------------------------------------------
class Part:
    __slots__ = ("screen", "x", "y", "vx", "vy", "life", "age", "r", "col", "g", "kind", "px", "py")

    def __init__(self, screen, x, y, vx, vy, life, r, col, g=0.0, kind="dot"):  # noqa: ANN001
        self.screen, self.x, self.y, self.vx, self.vy = screen, x, y, vx, vy
        self.life, self.age, self.r, self.col, self.g, self.kind = life, 0.0, r, col, g, kind
        self.px, self.py = x, y


class Stage:
    def __init__(self, cfg: dict, model: Model, host: str, shots: list[float]) -> None:
        set_dpi_aware()
        self.cfg, self.model, self.host = cfg, model, host
        self.root = tk.Tk()
        self.root.withdraw()
        self.wins: dict[str, dict] = {}       # screen id -> window info
        self.all_windows: list[tk.Toplevel] = []
        mons = monitors()
        for (mx, my, mw, mh) in mons:
            tl = tk.Toplevel(self.root)
            tl.configure(bg="black", cursor="none")
            tl.overrideredirect(True)               # no frame; exact geometry stays on its own monitor
            tl.geometry(f"{mw}x{mh}+{mx}+{my}")
            tl.attributes("-topmost", True)
            tl.update_idletasks()
            tl.lift()
            cv = tk.Canvas(tl, width=mw, height=mh, bg="black", highlightthickness=0, bd=0, cursor="none")
            cv.pack(fill="both", expand=True)
            self.all_windows.append(tl)
            sid = next((s["id"] for s in cfg["screens"] if s["host"] == host and s["w"] == mw and s["h"] == mh
                        and abs(s["x"] - mx) < 40 and abs(s["y"] - my) < 40), None)
            if sid is None:
                sid = next((s["id"] for s in cfg["screens"] if s["host"] == host and s["w"] == mw and s["h"] == mh
                            and s["id"] not in self.wins), None)
            if sid:
                self.wins[sid] = {"cv": cv, "tl": tl, "x": mx, "y": my, "w": mw, "h": mh}
            else:
                log(f"monitor {mw}x{mh}@({mx},{my}) is not in screens.json for host {host}: black only")
        for sid, w in self.wins.items():
            log(f"screen {sid} -> monitor {w['w']}x{w['h']}@({w['x']},{w['y']})")
        self.parts: list[Part] = []
        self.rng = random.Random(5)
        self.stars: dict[str, list[tuple[float, float, float]]] = {}
        for sid, w in self.wins.items():
            self.stars[sid] = [(self.rng.uniform(0, w["w"]), self.rng.uniform(0, w["h"]), self.rng.uniform(0.2, 0.7))
                               for _ in range(20)]
        self.trail: deque = deque(maxlen=12)
        self.scarf: list[list[float]] = []
        self.scarf_screen = ""
        self.landed_idx = 0
        self.fw_idx = 0
        self.shake: dict[str, float] = {}
        self.last_t = 0.0
        self.next_dust = 0.0
        self.plat_hit: dict[int, float] = {}
        self.shots = sorted(shots)
        self.shots_done: set[float] = set()
        self.frames = 0
        self.paint_ms = 0.0
        self.sum_ms = 0.0
        self.max_ms = 0.0
        self.reason = "finished"
        self.ended = False

    # --- effects ---------------------------------------------------------------------------------------------
    def dust(self, sid: str, x: float, y: float, n: int, spread: float = 200) -> None:
        for _ in range(n):
            self.parts.append(Part(sid, x + self.rng.uniform(-24, 24), y, self.rng.uniform(-spread, spread),
                                   self.rng.uniform(-110, -10), self.rng.uniform(0.4, 0.8), self.rng.uniform(8, 18),
                                   "#cfe9ee", 140.0))

    def sparks(self, sid: str, x: float, y: float, n: int) -> None:
        for _ in range(n):
            self.parts.append(Part(sid, x, y, self.rng.uniform(-200, 200), self.rng.uniform(-260, 30),
                                   self.rng.uniform(0.4, 0.9), self.rng.uniform(3, 6),
                                   self.rng.choice(("#ffe14a", "#ff9b3b", "#ffffff")), 600.0))

    def firework(self, sid: str, x: float, y: float, seed: int) -> None:
        r = random.Random(seed)
        cols = [("#ff5d8f", "#ffd1e0"), ("#5dffb0", "#d6ffe9"), ("#5db7ff", "#d9efff"), ("#ffd25d", "#fff3cf"),
                ("#c85dff", "#eed6ff")][seed % 5]
        n = 110
        for i in range(n):
            a = 2 * math.pi * i / n + r.uniform(-0.05, 0.05)
            sp = r.uniform(260, 760) * (1.0 if i % 2 else 0.6)
            self.parts.append(Part(sid, x, y, math.cos(a) * sp, math.sin(a) * sp, r.uniform(1.3, 2.2),
                                   r.uniform(5, 9), cols[i % 2], 300.0, "fw"))
        self.parts.append(Part(sid, x, y, 0, 0, 0.25, 70, "#ffffff", 0.0, "flash"))

    def step_parts(self, dt: float) -> None:
        for p in self.parts:
            p.age += dt
            p.px, p.py = p.x, p.y
            p.x += p.vx * dt
            p.y += p.vy * dt
            p.vy += p.g * dt
            drag = 0.992 if p.kind == "fw" else 0.985
            p.vx *= drag
            p.vy *= drag if p.kind == "fw" else 1.0
        self.parts = [p for p in self.parts if p.age < p.life][-900:]

    # --- drawing ---------------------------------------------------------------------------------------------
    def draw_frame(self, t: float) -> None:
        m = self.model
        dt = clamp(t - self.last_t, 1e-3, 0.1)
        self.last_t = t
        st = m.state(t)
        mine = st.screen in self.wins
        # events: landings (dust, shake, platform glow)
        while self.landed_idx < len(m.landings) and t >= m.landings[self.landed_idx]["t"]:
            lan = m.landings[self.landed_idx]
            self.landed_idx += 1
            if lan["screen"] in self.wins:
                self.dust(lan["screen"], lan["x"], lan["y"], 18)
                if lan["big"]:
                    self.shake[lan["screen"]] = 22.0
                if lan["plat"] is not None:
                    self.plat_hit[lan["plat"]] = t
        while self.fw_idx < len(m.fireworks) and t >= m.fireworks[self.fw_idx]["t"]:
            fw = m.fireworks[self.fw_idx]
            self.fw_idx += 1
            if fw["screen"] in self.wins:
                self.firework(fw["screen"], fw["x"], fw["y"], fw["seed"])
        if mine and st.pose == "run" and t >= self.next_dust:
            self.dust(st.screen, st.x - st.face * 22, st.y, 2, 70)
            self.next_dust = t + 0.08
        if mine and st.rope and st.pose == "hang":
            self.sparks(st.screen, st.rope[2], st.rope[3], 1)
        self.step_parts(dt)
        for k in list(self.shake):
            self.shake[k] *= 0.86
        # scarf (verlet chain) and trail
        if mine:
            scale = m.scale_of(m.scr[st.screen])
            man = build_man(st, scale, t)
            neck = man["neck"]
            if st.screen != self.scarf_screen or not self.scarf:
                self.scarf = [[neck[0], neck[1], neck[0], neck[1]] for _ in range(9)]
                self.scarf_screen = st.screen
            seglen = 15 * scale / 1.4 * 1.2
            self.scarf[0][0], self.scarf[0][1] = neck
            wind_x = -st.vx * 0.9 - st.face * 140
            for i in range(1, len(self.scarf)):
                p = self.scarf[i]
                vx = (p[0] - p[2]) * 0.92
                vy = (p[1] - p[3]) * 0.92
                p[2], p[3] = p[0], p[1]
                p[0] += vx + wind_x * dt * dt * 6
                p[1] += vy + (420 + 380 * (1 if st.pose != "run" else 0)) * dt * dt - 0.25 * abs(st.vx) * dt * dt
            for _ in range(3):
                for i in range(1, len(self.scarf)):
                    a, b = self.scarf[i - 1], self.scarf[i]
                    dx, dy = b[0] - a[0], b[1] - a[1]
                    d = math.hypot(dx, dy) or 1.0
                    k = (d - seglen) / d
                    if i == 1:
                        b[0] -= dx * k
                        b[1] -= dy * k
                    else:
                        a[0] += dx * k * 0.5
                        a[1] += dy * k * 0.5
                        b[0] -= dx * k * 0.5
                        b[1] -= dy * k * 0.5
                self.scarf[0][0], self.scarf[0][1] = neck
            self.trail.append((st.screen, man["hip"][0], man["hip"][1]))
        else:
            self.scarf = []
            self.trail.clear()
        for sid, w in self.wins.items():
            self.draw_window(sid, w, st, t, mine and st.screen == sid)

    def draw_window(self, sid: str, w: dict, st: St, t: float, has_man: bool) -> None:
        cv: tk.Canvas = w["cv"]
        cv.delete("all")                      # a full clear is far cheaper to paint than partial updates on a big canvas
        m = self.model
        sc = m.scr[sid]
        amp = self.shake.get(sid, 0.0)
        ox = self.rng.uniform(-amp, amp) if amp > 0.5 else 0.0
        oy = self.rng.uniform(-amp, amp) if amp > 0.5 else 0.0

        def P(x: float, y: float) -> tuple[float, float]:
            return x + ox, y + oy

        for x, y, br in self.stars[sid]:
            cv.create_rectangle(*P(x - 1.5, y - 1.5), *P(x + 1.5, y + 1.5), fill=mix("#000000", "#7f98bd", br), outline="")
        # floor line of the current run, crates
        for seg in m.segs:
            if seg["kind"] == "run" and seg["p1"][0] == sid and seg["t0"] - 1 < t < seg["t1"] + 1.5:
                y = seg["p1"][2]
                cv.create_line(*P(0, y), *P(w["w"], y), fill="#0e3b46", width=3)
                cv.create_line(*P(0, y + 6), *P(w["w"], y + 6), fill="#082028", width=2)
        for c in m.crates:
            if c["screen"] == sid:
                S = m.scale_of(sc)
                s = 40 * S / 1.4
                cv.create_rectangle(*P(c["x"] - s, c["y"] - 2 * s), *P(c["x"] + s, c["y"]), fill="#7a4e24",
                                    outline=GLOW_MID, width=3)
                cv.create_line(*P(c["x"] - s, c["y"] - 2 * s), *P(c["x"] + s, c["y"]), fill="#3a2410", width=3)
        # glowing platforms
        for i, pl in enumerate(m.platforms):
            if pl["screen"] != sid or not (pl["t_show"] < t < pl["t_end"]):
                continue
            lit = math.exp(-(t - self.plat_hit[i]) / 0.8) if i in self.plat_hit else 0.0
            col = mix("#1b5560", "#ffffff", 0.25 + 0.75 * lit)
            glow = mix("#06242b", "#35e6ff", 0.2 + 0.8 * lit)
            x0, x1, y = pl["x"] - pl["w"] / 2, pl["x"] + pl["w"] / 2, pl["y"] + 8
            cv.create_line(*P(x0, y), *P(x1, y), fill=glow, width=26 + 20 * lit, capstyle="round")
            cv.create_line(*P(x0, y), *P(x1, y), fill=col, width=9, capstyle="round")
        # rope
        if has_man and st.rope:
            ax, ay, bx, by = st.rope
            cv.create_line(*P(ax, ay), *P(bx, by), fill="#4a2f10", width=11)
            cv.create_line(*P(ax, ay), *P(bx, by), fill=ROPE_COL, width=5)
            cv.create_oval(*P(ax - 16, ay - 16), *P(ax + 16, ay + 16), fill="#4a2f10", outline=ROPE_COL, width=3)
        # particles
        for p in self.parts:
            if p.screen != sid:
                continue
            k = p.age / p.life
            if p.kind == "flash":
                r = p.r * (1 + 2.2 * k)
                cv.create_oval(*P(p.x - r, p.y - r), *P(p.x + r, p.y + r), fill=mix("#ffffff", "#000000", k), outline="")
            elif p.kind == "fw":
                col = mix(p.col, "#000000", k * k)
                lw = max(1.0, p.r * (1 - k))
                cv.create_line(*P(p.px, p.py), *P(p.x, p.y), fill=mix(p.col, "#000000", 0.6 + 0.4 * k), width=lw * 2.4,
                               capstyle="round")
                cv.create_line(*P(p.px, p.py), *P(p.x, p.y), fill=col, width=lw, capstyle="round")
            else:
                col = mix(p.col, "#000000", k * 0.9)
                r = p.r * (1 - 0.45 * k)
                cv.create_oval(*P(p.x - r, p.y - r), *P(p.x + r, p.y + r), fill=col, outline="")
        # motion trail
        if has_man:
            n = len(self.trail)
            for i, (s2, x, y) in enumerate(self.trail):
                if s2 != sid or n < 3 or st.pose not in ("run", "jump", "hang"):
                    continue
                k = i / n
                r = 4 + 9 * k
                cv.create_oval(*P(x - r, y - r), *P(x + r, y + r), fill=mix("#000000", "#145a66", k), outline="")
        if has_man:
            self.draw_man(cv, P, st, t, sc)
        # countdown and title
        if sid == m.segs[0]["p0"][0]:
            self.draw_countdown(cv, P, w, t)
        # finale text
        if has_man and st.pose == "bow":
            cv.create_text(*P(w["w"] / 2, w["h"] * 0.22), text="THE END", fill="#ffffff",
                           font=("Segoe UI Black", 80, "bold"))
        if has_man and st.pose == "cheer":
            cv.create_text(*P(w["w"] / 2, w["h"] * 0.22), text="THANK YOU!", fill=mix("#ffd25d", "#ffffff", 0.5 + 0.5 * math.sin(t * 6)),
                           font=("Segoe UI Black", 80, "bold"))


    def draw_countdown(self, cv: tk.Canvas, P, w: dict, t: float) -> None:  # noqa: ANN001
        if t < 0 or t >= T_GO + 0.6:
            return
        cx, cy = w["w"] / 2, w["h"] * 0.38
        if t < 0.8:
            cv.create_text(*P(cx, cy - 20), text="RUNNING MAN 2", fill=mix("#000000", CORE, ease(t / 0.5)),
                           font=("Segoe UI Black", int(48 + 24 * ease(t / 0.6)), "bold"))
            return
        n = 3 - int((t - 0.8) / 0.9)
        label = str(n) if n >= 1 and t < 0.8 + 2.7 else "GO!"
        if t >= 0.8 + 2.7:
            frac = (t - 3.5) / 0.7
        else:
            frac = ((t - 0.8) % 0.9) / 0.9
        size = int(90 + 120 * (1 - frac) ** 2 + (60 if label == "GO!" else 0))
        col = mix("#000000", "#ffd25d" if label != "GO!" else "#5dffb0", 1 - clamp(frac - 0.6) * 2.5)
        cv.create_text(*P(cx + 5, cy + 5), text=label, fill="#0a1a20", font=("Segoe UI Black", size, "bold"))
        cv.create_text(*P(cx, cy), text=label, fill=col, font=("Segoe UI Black", size, "bold"))

    def draw_man(self, cv: tk.Canvas, P, st: St, t: float, sc: dict) -> None:  # noqa: ANN001
        S = self.model.scale_of(sc)
        man = build_man(st, S, t)
        pivot = man["hip"]
        lines = [xform(pts, st, pivot) for pts in man["lines"]]
        (hx, hy), = xform([man["head"]], st, pivot)
        hr = man["r"]
        # scarf
        if self.scarf and self.scarf_screen == st.screen:
            flat = []
            for p in self.scarf:
                flat.extend(P(p[0], p[1]))
            cv.create_line(*flat, fill="#5a1626", width=int(14 * S / 1.4) + 6, smooth=True, capstyle="round")
            cv.create_line(*flat, fill=SCARF_COL, width=int(14 * S / 1.4), smooth=True, capstyle="round")
        # glowing outline, then the core of each limb
        W = 8 * S / 1.4
        for width, col in ((W + 16, GLOW_OUT), (W + 8, GLOW_MID)):
            for pts in lines:
                flat = [v for p in pts for v in P(*p)]
                cv.create_line(*flat, fill=col, width=width, capstyle="round", joinstyle="round")
        for pts in lines:
            flat = [v for p in pts for v in P(*p)]
            cv.create_line(*flat, fill=CORE, width=W, capstyle="round", joinstyle="round")
        # head
        x, y = P(hx, hy)
        cv.create_oval(x - hr - 8, y - hr - 8, x + hr + 8, y + hr + 8, fill=GLOW_OUT, outline="")
        cv.create_oval(x - hr - 3, y - hr - 3, x + hr + 3, y + hr + 3, fill=GLOW_MID, outline="")
        cv.create_oval(x - hr, y - hr, x + hr, y + hr, fill=CORE, outline="")
        f = st.face
        look = f * hr * 0.28
        for ex in (x + look - hr * 0.30 * f * -1 * 0 + hr * 0.12 * f, x + look + hr * 0.62 * f):
            cv.create_oval(ex - hr * 0.26, y - hr * 0.42, ex + hr * 0.26, y + hr * 0.1, fill="#ffffff", outline="#0b4d5a", width=2)
            cv.create_oval(ex + f * hr * 0.06 - hr * 0.12, y - hr * 0.26, ex + f * hr * 0.06 + hr * 0.12, y - hr * 0.02,
                           fill="#101820", outline="")
        mx = x + f * hr * 0.45
        if man["mouth"] == "open":
            cv.create_oval(mx - hr * 0.25, y + hr * 0.30, mx + hr * 0.25, y + hr * 0.72, fill="#7a1f2e", outline="#101820", width=2)
        else:
            cv.create_arc(mx - hr * 0.4, y + hr * 0.05, mx + hr * 0.4, y + hr * 0.7, start=200, extent=140, style="arc",
                          outline="#101820", width=3)
        if st.pose == "ready" and t > T_GO - 0.7:
            cv.create_text(x + f * hr * 2, y - hr * 2.4, text="!", fill="#ffd25d", font=("Segoe UI Black", 40, "bold"))

    # --- the loop --------------------------------------------------------------------------------------------
    def close(self) -> None:
        if self.ended:
            return
        self.ended = True
        for tl in self.all_windows:
            try:
                tl.destroy()
            except tk.TclError:
                pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def snapshot(self, label: str) -> None:
        try:
            import mss
            import mss.tools
        except ImportError:
            return
        SHOT_DIR.mkdir(exist_ok=True)
        with mss.mss() as sct:
            shot = sct.grab(sct.monitors[0])
            mss.tools.to_png(shot.rgb, shot.size, output=str(SHOT_DIR / f"{self.host}_{label}.png"))


# --- lights (leader only) ------------------------------------------------------------------------------------
class Lights:
    N = 600

    def __init__(self, cfg: dict, model: Model) -> None:
        self.cfg, self.model = cfg, model
        self.addr = tuple(cfg.get("wled", ["", 21324]))
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.pos: dict[str, float] = {}
        self.frames = 0
        self.rng = random.Random(9)

    def led(self, sid: str, st: St) -> tuple[float, float]:
        sc = self.model.scr[sid]
        lo, hi = sc["zone"]
        frac = st.x / sc["w"] if sc.get("axis", "x") == "x" else 1 - st.y / sc["h"]
        if sc.get("rev"):
            frac = 1 - frac
        return lo + clamp(frac) * (hi - lo), 1.0

    def send(self, t: float) -> None:
        m = self.model
        buf = bytearray(self.N * 3)

        def put(i: int, col: tuple[int, int, int], k: float = 1.0) -> None:
            if 0 <= i < self.N:
                for c in range(3):
                    buf[i * 3 + c] = max(buf[i * 3 + c], int(col[c] * k * 0.85))

        for lan in m.landings:
            age = t - lan["t"]
            if 0 <= age < 0.35:
                lo, hi = m.scr[lan["screen"]]["zone"]
                for i in range(lo, hi + 1):
                    put(i, (255, 255, 255), (1 - age / 0.35) ** 2)
        if t >= T_GO:
            st = m.state(t)
            sc = m.scr[st.screen]
            lo, hi = sc["zone"]
            target, _ = self.led(st.screen, st)
            prev = self.pos.get(st.screen, target)
            pos = prev + (target - prev) * 0.35
            self.pos[st.screen] = pos
            direction = 1 if target >= prev else -1
            if t < m.fin_t0:
                for k in range(26):
                    i = int(round(pos - direction * k))
                    if lo <= i <= hi:
                        put(i, (150, 255, 0), (0.78 ** k) if k < 12 else 0.0)
            else:
                for i in range(233, 300):
                    put(i, (150, 255, 0), 0.4 + 0.3 * math.sin(t * 6 + i * 0.2))
                for _ in range(90):
                    c = self.rng.choice(((255, 80, 140), (255, 210, 80), (90, 255, 170), (90, 180, 255), (200, 90, 255)))
                    put(self.rng.randrange(self.N), c, self.rng.uniform(0.4, 1.0))
        elif t > T_GO - 3:
            if t >= 0.8:
                for i in range(233, 300):
                    put(i, (255, 210, 80), 0.25 + 0.5 * ((t - 0.8) % 0.9 < 0.3))
        self._push(buf)

    def _push(self, buf: bytearray) -> None:
        try:
            for start in (0, 300):
                chunk = bytes(buf[start * 3:(start + 300) * 3])
                self.sock.sendto(bytes([4, 2, (start >> 8) & 0xFF, start & 0xFF]) + chunk, self.addr)
            self.frames += 1
        except OSError:
            pass


# --- the wake / sleep show (v2.2): a gold sand stream and the ARVEX face ----------------------------------------
def catmull(pts: list[list[float]], u: float) -> tuple[float, float]:
    """A smooth point along the polyline `pts` (fractions of a screen) at u in 0..1."""
    n = len(pts) - 1
    f = clamp(u) * n
    i = min(int(f), n - 1)
    k = f - i
    p0, p1, p2, p3 = pts[max(i - 1, 0)], pts[i], pts[i + 1], pts[min(i + 2, n)]

    def c(a: float, b: float, cc: float, d: float) -> float:
        return 0.5 * (2 * b + (-a + cc) * k + (2 * a - 5 * b + 4 * cc - d) * k * k + (-a + 3 * b - 3 * cc + d) * k ** 3)

    return c(p0[0], p1[0], p2[0], p3[0]), c(p0[1], p1[1], p2[1], p3[1])


class SandModel:
    """Timeline of the wake / sleep show. Every PC builds the same one from screens.json["shows"]."""

    def __init__(self, cfg: dict, kind: str, face: str | None = None, host: str | None = None, solo: bool = False) -> None:
        show = cfg["shows"][kind]
        reverse = "reverse_of" in show
        base = cfg["shows"][show["reverse_of"]] if reverse else show
        self.kind = kind
        self.scr = {s["id"]: s for s in cfg["screens"]}
        segs = [dict(s) for s in base["path"]]
        face_id = face if face in self.scr else base.get("face", "TOP")
        if solo and host:
            face_id = base.get("solo_face", face_id)
            segs = [s for s in segs if s.get("face") or self.scr[s["screen"]]["host"] == host]
        for s in segs:
            if s.get("face"):
                s["screen"] = face_id
        self.face = face_id
        speed = float(show.get("speed", 1.0))
        if reverse:
            segs = [dict(s, pts=list(reversed(s["pts"]))) for s in reversed(segs)]
        self.gather = float(base.get("gather", 1.4))
        self.hold = float(show.get("hold", base.get("hold", 0.5)))
        self.flash_len = float(base.get("flash", 0.4))
        self.brk = float(show.get("break", 1.0))
        self.tail = float(show.get("tail", 0.3))
        t = (self.hold + self.brk) if reverse else 0.0
        self.t_travel0 = t
        for s in segs:
            s["t0"] = t
            t += s["dur"] / speed
            s["t1"] = t
        self.segs = segs
        self.t_travel1 = t
        if reverse:
            self.total = t + self.tail
        else:
            self.t_hold = t + self.gather
            self.t_flash = self.t_hold + self.hold
            self.total = self.t_flash + self.flash_len

    def head(self, t: float) -> tuple[str, float, float] | None:
        for s in self.segs:
            if s["t0"] <= t < s["t1"]:
                sc = self.scr[s["screen"]]
                x, y = catmull(s["pts"], (t - s["t0"]) / (s["t1"] - s["t0"]))
                return s["screen"], x * sc["w"], y * sc["h"]
        return None

    def k(self, t: float) -> float:
        """How formed the face is, 0 (sand) to 1 (face)."""
        if self.kind == "wake":
            return ease((t - self.t_travel1) / self.gather) if t >= self.t_travel1 else 0.0
        if t < self.hold:
            return 1.0
        return 1.0 - ease((t - self.hold) / self.brk)

    def flash(self, t: float) -> float:
        if self.kind != "wake" or t < self.t_flash:
            return 0.0
        return clamp(1.0 - (t - self.t_flash) / self.flash_len)

    def progress(self, t: float) -> float:
        """For the light strip: the loading bar (wake) or the brightness (sleep)."""
        if self.kind == "wake":
            return clamp(t / max(self.t_hold, 1e-6))
        return 1.0 - ease((t - self.hold * 0.5) / max(self.total - self.hold * 0.5 - self.tail, 1e-6))


class SandStage(Stage):
    def __init__(self, cfg: dict, model: SandModel, host: str, shots: list[float]) -> None:
        super().__init__(cfg, model, host, shots)
        self.hist: deque = deque(maxlen=10)
        self.fp: list[tuple[float, float, float, float, float]] = []   # target x, y, start x, y, swirl
        w = self.wins.get(model.face)
        if w:
            r = random.Random(77)
            cx, cy, big = w["w"] / 2, w["h"] * 0.46, 0.26 * min(w["w"], w["h"])
            targets = []
            for i in range(170):
                a = 2 * math.pi * i / 170
                targets.append((cx + big * math.cos(a), cy + big * math.sin(a)))
            for sg in (-1, 1):
                for i in range(20):
                    a = 2 * math.pi * i / 20
                    targets.append((cx + sg * 0.42 * big + 0.12 * big * math.cos(a), cy - 0.22 * big + 0.12 * big * math.sin(a)))
            for i in range(50):
                a = math.radians(25 + 130 * i / 49)          # below the eyes, curving down: a smile
                targets.append((cx + 0.55 * big * math.cos(a), cy + 0.12 * big + 0.55 * big * math.sin(a)))
            for tx, ty in targets:
                a = r.uniform(0, 2 * math.pi)
                d = r.uniform(0.3, 0.75) * max(w["w"], w["h"]) * 0.5
                self.fp.append((tx, ty, cx + d * math.cos(a), cy + d * math.sin(a), r.uniform(-1.6, 1.6)))

    def draw_frame(self, t: float) -> None:
        m: SandModel = self.model  # type: ignore[assignment]
        dt = clamp(t - self.last_t, 1e-3, 0.1)
        self.last_t = t
        hd = m.head(t)
        if hd and hd[0] in self.wins:
            sid, hx, hy = hd
            sc = min(self.wins[sid]["w"], self.wins[sid]["h"]) / 1080
            for _ in range(4):
                self.parts.append(Part(sid, hx + self.rng.uniform(-6, 6), hy + self.rng.uniform(-6, 6),
                                       self.rng.uniform(-70, 70), self.rng.uniform(-60, 70), self.rng.uniform(0.4, 0.9),
                                       self.rng.uniform(2.2, 4.6) * max(sc, 0.8),
                                       self.rng.choice(("#ffd27a", "#ffb938", "#ffe9b0", "#fff4c9")), 520.0))
            self.hist.append((sid, hx, hy))
        elif hd is None:
            self.hist.clear()
        self.step_parts(dt)
        k = m.k(t)
        for sid, w in self.wins.items():
            self.draw_window(sid, w, hd, t, k, m)

    def draw_window(self, sid: str, w: dict, hd, t: float, k: float, m: SandModel) -> None:  # type: ignore[override]  # noqa: ANN001
        cv: tk.Canvas = w["cv"]
        cv.delete("all")
        s = max(min(w["w"], w["h"]) / 1080, 0.8)
        for p in self.parts:
            if p.screen != sid:
                continue
            kk = p.age / p.life
            r = p.r * (1 - 0.5 * kk)
            cv.create_oval(p.x - r, p.y - r, p.x + r, p.y + r, fill=mix(p.col, "#000000", kk * 0.9), outline="")
        n = len(self.hist)
        for i, (s2, x, y) in enumerate(self.hist):
            if s2 == sid and n > 2:
                rr = (3 + 8 * i / n) * s
                cv.create_oval(x - rr, y - rr, x + rr, y + rr, fill=mix("#000000", "#7a5a10", i / n), outline="")
        if hd and hd[0] == sid:
            _, x, y = hd
            for rr, col in ((24 * s, "#4a3300"), (14 * s, "#ffb938"), (7 * s, "#fff4c9")):
                cv.create_oval(x - rr, y - rr, x + rr, y + rr, fill=col, outline="")
        if sid == m.face and self.fp and (k > 0.001 or (m.kind == "wake" and t >= m.t_travel1)):
            col = mix("#ffd27a", "#5ee7ff", k)
            pulse = 0.6 * math.sin(t * 7) if k > 0.98 else 0.0
            r = (2.6 + pulse) * s
            for tx, ty, sx, sy, sw in self.fp:
                d = 1 - k
                dx, dy = (sx - tx) * d, (sy - ty) * d
                c, sn = math.cos(d * sw), math.sin(d * sw)
                x, y = tx + dx * c - dy * sn, ty + dx * sn + dy * c
                cv.create_oval(x - r, y - r, x + r, y + r, fill=col, outline="")
            if k > 0.9:
                a = clamp((k - 0.9) * 10)
                cv.create_text(w["w"] / 2, w["h"] * 0.46 + 0.26 * min(w["w"], w["h"]) + 70 * s, text="ARVEX",
                               fill=mix("#000000", "#5ee7ff", a), font=("Segoe UI Black", int(46 * s), "bold"))
            fl = m.flash(t)
            if fl > 0:
                rr = (0.3 + (1 - fl) * 1.6) * min(w["w"], w["h"]) * 0.5
                cx, cy = w["w"] / 2, w["h"] * 0.46
                cv.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, outline=mix("#000000", "#aaffff", fl), width=int(10 * s) + 2)


class ShowLights(Lights):
    """The strip for the wake / sleep show: a cyan loading bar and a flash (wake), or a fade to off (sleep)."""

    def send(self, t: float) -> None:
        m: SandModel = self.model  # type: ignore[assignment]
        buf = bytearray(self.N * 3)
        cyan = (0, 255, 255)
        if t >= 0:
            if m.kind == "wake":
                fill = int(m.progress(t) * self.N)
                for i in range(fill):
                    b = 0.45 + 0.4 * i / self.N
                    for c in range(3):
                        buf[i * 3 + c] = int(cyan[c] * b)
                for i in range(max(0, fill - 8), fill):
                    buf[i * 3:i * 3 + 3] = bytes((110, 255, 255))
                fl = m.flash(t)
                if fl > 0:
                    for i in range(self.N):
                        buf[i * 3:i * 3 + 3] = bytes((int(150 * fl), int(255 * fl), int(255 * fl)))
            else:
                b = clamp(m.progress(t))
                for i in range(self.N):
                    buf[i * 3:i * 3 + 3] = bytes((0, int(255 * b * 0.85), int(255 * b * 0.85)))
        self._push(buf)


# --- the standing desk, for the shows only: ONE short tap of M4 (highest) or M1 (lowest), never a save ---------
DESK_URL = "http://127.0.0.1:8790"
_desk_pressed = False


def desk_tap(button: str) -> str:
    """One quick tap (500 ms, no save) on a saved height. Only m4 and m1, once per process. Never raises."""
    global _desk_pressed
    b = button.lower()
    if b not in ("m4", "m1"):
        return "refused: only m4 or m1"
    if _desk_pressed:
        return "refused: already pressed once"
    _desk_pressed = True
    try:
        import urllib.request
        with urllib.request.urlopen(f"{DESK_URL}/press?b={b}&ms=500", timeout=4) as r:  # noqa: S310 - local bridge
            reply = r.read().decode(errors="replace").strip()
        return reply or "no reply"
    except Exception as exc:                       # the desk is a bonus: any error just skips it
        return f"skipped: {type(exc).__name__}"


# --- two-PC sync ---------------------------------------------------------------------------------------------
def leader_handshake(cfg: dict, force_solo: bool) -> tuple[socket.socket, bool]:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", 0))
    sock.settimeout(0.2)
    addr = (os.environ.get("RUNNER_FOLLOWER_IP", cfg["follower_ip"]), cfg["port"])
    ready = False
    if not force_solo:
        end = time.time() + 4.0
        while time.time() < end and not ready:
            try:
                sock.sendto(json.dumps({"type": "hello"}).encode(), addr)
            except OSError:
                break
            try:
                data, _ = sock.recvfrom(2048)
                ready = json.loads(data.decode()).get("type") == "ready"
            except (TimeoutError, OSError, ValueError):
                pass
    return sock, ready


class Beat(threading.Thread):
    """Leader: repeats the start packet, then a heartbeat twice a second, then stop packets."""

    def __init__(self, sock: socket.socket, addr: tuple, t0: float, mode: str, extra: dict | None = None) -> None:
        super().__init__(daemon=True)
        self.sock, self.addr, self.t0, self.mode = sock, addr, t0, mode
        self.extra = extra or {}
        self.halt = threading.Event()

    def run(self) -> None:
        n = 0
        while not self.halt.is_set():
            kind = "start" if n < 12 else "hb"
            msg = {"type": kind, "t0": self.t0, "mode": self.mode, "now": time.time(), **self.extra}
            try:
                self.sock.sendto(json.dumps(msg).encode(), self.addr)
            except OSError:
                pass
            n += 1
            self.halt.wait(0.1 if n < 12 else 0.5)
        for _ in range(5):
            try:
                self.sock.sendto(json.dumps({"type": "stop"}).encode(), self.addr)
            except OSError:
                pass
            time.sleep(0.05)


def esc_down() -> bool:
    return bool(ctypes.windll.user32.GetAsyncKeyState(0x1B) & 0x8000)


def run_show(cfg: dict, path: list[dict], host: str, t0_fn, lights: Lights | None, shots: list[float],  # noqa: ANN001
             stop_flag: threading.Event, cleanup=None, loop: bool = False, model=None, stage_cls=Stage) -> Stage:  # noqa: ANN001
    model = model or Model(cfg, path)
    stage = stage_cls(cfg, model, host, shots)
    log(f"v{VERSION} planned length {model.total:.1f}s, segments {len(model.segs)}, host {host}")
    start = time.perf_counter()
    state: dict = {}

    def tick() -> None:
        if stage.ended:
            return
        try:
            tick_body()
        except Exception:                      # one bad frame must never leave the screens black
            import traceback
            log("ERROR in a frame, closing the stage: " + traceback.format_exc().replace(chr(10), " | "))
            stage.reason = "error"
            stage.close()

    def tick_body() -> None:
        state["last_tick"] = time.perf_counter()
        t_ms = time.perf_counter()
        t = t0_fn()
        if esc_down() or STOP_FILE.exists() or stop_flag.is_set():
            stage.reason = "stopped"
            stage.close()
            return
        if t >= model.total or t >= float(os.environ.get("RUNNER_MAX", "1e9")):
            stage.close()
            return
        if t >= -0.5:
            stage.draw_frame(t)
            p0 = time.perf_counter()
            stage.root.update_idletasks()          # paint now, so the timing below includes the drawing
            stage.paint_ms += (time.perf_counter() - p0) * 1000
        for s in stage.shots:
            if t >= s and s not in stage.shots_done:
                stage.shots_done.add(s)
                stage.root.after(40, lambda s=s: stage.snapshot(f"t{int(s):02d}"))
        stage.frames += 1
        ms = (time.perf_counter() - t_ms) * 1000
        stage.sum_ms += ms
        stage.max_ms = max(stage.max_ms, ms)
        state["next"] += 1 / 60
        now = time.perf_counter()
        if state["next"] < now - 0.05:
            state["next"] = now
        stage.root.after(max(1, int((state["next"] - now) * 1000)), tick)

    def light_loop() -> None:
        nxt = time.perf_counter()
        while not stage.ended and not stop_flag.is_set():
            lights.send(t0_fn())
            nxt += 1 / 60
            time.sleep(max(0.0, nxt - time.perf_counter()))

    def watchdog() -> None:
        """Last line of defence: Esc, the stop file, a frozen window or an overrun all end the process."""
        while not stage.ended:
            time.sleep(0.1)
            reason = ""
            if esc_down():
                reason = "esc"
            elif STOP_FILE.exists():
                reason = "stop file"
            elif stop_flag.is_set():
                reason = "stopped by leader"
            elif time.perf_counter() - state["last_tick"] > 2.0:
                reason = "frozen"
            elif t0_fn() > model.total + 4:
                reason = "overrun"
            if reason:
                log(f"watchdog ends the show: {reason}")
                try:
                    stage.root.after(0, stage.close)
                except (tk.TclError, RuntimeError):
                    pass
                time.sleep(0.4)
                if loop and reason != "frozen":
                    return                      # follower loop: just end this show, main() decides what next
                if cleanup:
                    cleanup()
                os._exit(0)

    state["next"] = time.perf_counter()
    state["last_tick"] = time.perf_counter()
    threading.Thread(target=watchdog, daemon=True).start()
    if lights:
        threading.Thread(target=light_loop, daemon=True).start()
    stage.root.after(20, tick)
    stage.root.mainloop()
    elapsed = time.perf_counter() - start
    log(f"done reason={stage.reason} elapsed={elapsed:.1f}s frames={stage.frames} ({stage.frames / max(elapsed, 0.01):.1f}/s) "
        f"avg_ms={stage.sum_ms / max(stage.frames, 1):.1f} paint_ms={stage.paint_ms / max(stage.frames, 1):.1f} "
        f"max_ms={stage.max_ms:.1f}"
        + (f" light_frames={lights.frames} ({lights.frames / max(elapsed, 0.01):.1f}/s)" if lights else ""))
    return stage


def main() -> None:
    args = sys.argv[1:]
    role = "follower" if "--role" in args and args[args.index("--role") + 1] == "follower" else "leader"
    host = args[args.index("--host") + 1] if "--host" in args else ("private" if role == "leader" else "dilshan")
    lights_on = "--no-lights" not in args and role == "leader"
    shots = [float(x) for x in args[args.index("--shots") + 1].split(",")] if "--shots" in args else []
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    LOG_FILE.write_text("", encoding="utf-8")
    if STOP_FILE.exists():
        STOP_FILE.unlink()
    set_dpi_aware()
    log(f"role={role} host={host} lights={'on' if lights_on else 'off'} monitors={monitors()}")
    stop_flag = threading.Event()
    show = args[args.index("--show") + 1] if "--show" in args else ""
    if show and show not in cfg.get("shows", {}):
        log(f"unknown show {show!r}: nothing to do")
        return
    face = args[args.index("--face") + 1] if "--face" in args else None
    desk = args[args.index("--desk") + 1] if "--desk" in args else ""
    if role == "leader" and show:
        sock, ready = leader_handshake(cfg, "--solo" in args)
        log(f"follower {'answered' if ready else 'did not answer'}: the {show} show, {'full' if ready else 'solo'}")
        model = SandModel(cfg, show, face, host, solo=not ready)
        lead = 3.0 if ready else 0.6
        t0 = time.time() + lead
        beat = Beat(sock, (os.environ.get("RUNNER_FOLLOWER_IP", cfg["follower_ip"]), cfg["port"]), t0, show,
                    {"face": model.face}) if ready else None
        if beat:
            beat.start()
        if desk:
            log("desk: " + desk_tap(desk))
        lights = ShowLights(cfg, model) if lights_on else None

        def show_cleanup() -> None:
            if beat:
                beat.halt.set()
                beat.join(timeout=1.5)

        run_show(cfg, [], host, lambda: time.time() - t0, lights, shots, stop_flag, show_cleanup, model=model,
                 stage_cls=SandStage)
        if beat:
            beat.halt.set()
            beat.join(timeout=2)
        return
    if role == "leader":
        sock, ready = leader_handshake(cfg, "--solo" in args)
        mode = "full" if ready else "solo"
        path = cfg["path"] if ready else cfg["solo_path"]
        t0 = time.time() + (5.0 if ready else 1.5)
        log(f"follower {'answered' if ready else 'did not answer'}: playing the {mode} path")
        beat = Beat(sock, (os.environ.get("RUNNER_FOLLOWER_IP", cfg["follower_ip"]), cfg["port"]), t0, mode) if ready else None
        if beat:
            beat.start()
        lights = Lights(cfg, Model(cfg, path)) if lights_on else None
        def cleanup() -> None:
            if beat:
                beat.halt.set()
                beat.join(timeout=1.5)

        run_show(cfg, path, host, lambda: time.time() - t0, lights, shots, stop_flag, cleanup)
        if beat:
            beat.halt.set()
            beat.join(timeout=2)
        return
    # follower: loops forever (until the stop file): wait for hello/start, play on the leader's clock, repeat
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", cfg["port"]))
    sock.settimeout(0.5)
    log(f"follower waiting on UDP {cfg['port']} (loops after each show; the stop file ends it)")
    shows = 0
    while not STOP_FILE.exists():
        info = {"t0": None, "mode": "full", "off": 0.0, "face": None}
        try:                                   # drop leftovers (old stop/heartbeat packets) from the last show
            sock.settimeout(0.05)
            while True:
                sock.recvfrom(4096)
        except (TimeoutError, OSError):
            pass
        sock.settimeout(0.5)
        while info["t0"] is None and not STOP_FILE.exists():
            try:
                data, addr = sock.recvfrom(4096)
            except (TimeoutError, OSError):
                continue
            try:
                msg = json.loads(data.decode())
            except ValueError:
                continue
            if msg.get("type") == "hello":
                sock.sendto(json.dumps({"type": "ready", "host": host}).encode(), addr)
            elif msg.get("type") in ("start", "hb"):
                off = msg["now"] - time.time()
                if time.time() + off - msg["t0"] > 90:      # an old heartbeat from a show that is long over
                    continue
                info.update(t0=msg["t0"], mode=msg.get("mode", "full"), off=off, face=msg.get("face"))
        if info["t0"] is None:
            break
        shows += 1
        log(f"show {shows}: start packet t0={info['t0']:.2f} mode={info['mode']} clock offset {info['off'] * 1000:.0f} ms")
        stop_flag = threading.Event()

        def listen(stop_flag=stop_flag, info=info) -> None:
            while not stop_flag.is_set():
                try:
                    data, _ = sock.recvfrom(4096)
                    msg = json.loads(data.decode())
                except (TimeoutError, OSError, ValueError):
                    continue
                if msg.get("type") == "stop":
                    stop_flag.set()
                elif msg.get("type") in ("start", "hb"):
                    info["off"] = 0.8 * info["off"] + 0.2 * (msg["now"] - time.time())

        lt = threading.Thread(target=listen, daemon=True)
        lt.start()
        is_show = info["mode"] in cfg.get("shows", {})
        path = [] if is_show else (cfg["path"] if info["mode"] == "full" else cfg["solo_path"])
        try:
            run_show(cfg, path, host, lambda info=info: time.time() + info["off"] - info["t0"], None, shots, stop_flag,
                     loop=True, model=SandModel(cfg, info["mode"], info["face"]) if is_show else None,
                     stage_cls=SandStage if is_show else Stage)
        except Exception:                      # a failed show must not stop the loop; the next hello starts a fresh one
            import traceback
            log("ERROR in show, back to waiting: " + traceback.format_exc().replace(chr(10), " | "))
        stop_flag.set()
        lt.join(timeout=1.5)                   # the listener must be gone before we read the socket again
        time.sleep(0.3)
    log("follower: stop file found, exiting")

if __name__ == "__main__":
    main()
    os._exit(0)

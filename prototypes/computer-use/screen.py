"""Screen access and the action filter for the computer-use spike.

Heavy deps (mss, pillow, pyautogui) are imported lazily so tests never load them.
"""
from __future__ import annotations

import base64
import io
from typing import Protocol

MAX_EDGE = 1568
MAX_TYPED = 200
ALLOWED_ACTIONS = {"screenshot", "left_click", "mouse_move", "type", "wait", "key"}
ALLOWED_KEYS = {"enter", "tab", "win", "super", "up", "down", "left", "right"}
MAX_WAIT_S = 5
# `type` may only enter these exact strings (case-insensitive). Anything else could be a command typed
# into Start, Run or an address bar, and `enter` is allowed, so free text is never safe.
ALLOWED_TYPED = {"notepad", "calculator", "calc", "settings", "hello from arvex", "2+2", "="}


class Rejected(Exception):
    """The model asked for something the allow-list does not permit."""


class Screen(Protocol):
    real_size: tuple[int, int]
    shot_size: tuple[int, int]

    def screenshot(self) -> bytes: ...
    def click(self, x: int, y: int) -> None: ...
    def move(self, x: int, y: int) -> None: ...
    def type(self, text: str) -> None: ...
    def key(self, key: str) -> None: ...


def shot_size_for(real: tuple[int, int], max_edge: int = MAX_EDGE) -> tuple[int, int]:
    w, h = real
    scale = min(1.0, max_edge / max(w, h))
    return max(1, round(w * scale)), max(1, round(h * scale))


def to_real(point: tuple[int, int], shot: tuple[int, int], real: tuple[int, int]) -> tuple[int, int]:
    """Convert model (screenshot-space) coordinates to real screen coordinates, in one place."""
    x = round(point[0] * real[0] / shot[0])
    y = round(point[1] * real[1] / shot[1])
    return min(max(x, 0), real[0] - 1), min(max(y, 0), real[1] - 1)


def check_action(name: str, args: dict) -> None:
    """Raise Rejected unless the action is on the allow-list."""
    if name not in ALLOWED_ACTIONS:
        raise Rejected(f"action '{name}' is not allowed")
    if name == "type":
        text = args.get("text")
        if not isinstance(text, str) or len(text) > MAX_TYPED:
            raise Rejected(f"typed text must be a string of at most {MAX_TYPED} characters")
        if any(ord(c) < 0x20 or ord(c) == 0x7F for c in text):
            raise Rejected("typed text must not contain control characters")
        if text.strip().lower() not in ALLOWED_TYPED:
            raise Rejected(f"only {sorted(ALLOWED_TYPED)} may be typed")
    elif name == "key":
        combo = str(args.get("text", "")).strip().lower()
        if combo not in ALLOWED_KEYS or args.get("repeat", 1) != 1:
            raise Rejected(f"key '{combo}' is not allowed")
    elif name in ("left_click", "mouse_move"):
        coord = args.get("coordinate")
        ok = isinstance(coord, (list, tuple)) and len(coord) == 2
        if not ok or not all(isinstance(c, (int, float)) for c in coord):
            raise Rejected("a coordinate [x, y] is required")
        if args.get("text"):
            raise Rejected("click modifiers are not allowed")
    elif name == "wait":
        d = args.get("duration", 1)
        if not isinstance(d, (int, float)) or not 0 <= d <= MAX_WAIT_S:
            raise Rejected(f"wait must be 0 to {MAX_WAIT_S} seconds")


class FakeScreen:
    """For tests: records actions, returns a fixed payload."""

    def __init__(self, real_size: tuple[int, int] = (1920, 1080)):
        self.real_size = real_size
        self.shot_size = shot_size_for(real_size)
        self.actions: list[tuple] = []

    def screenshot(self) -> bytes:
        self.actions.append(("screenshot",))
        return b"\x89PNG-fake"

    def click(self, x: int, y: int) -> None:
        self.actions.append(("click", x, y))

    def move(self, x: int, y: int) -> None:
        self.actions.append(("move", x, y))

    def type(self, text: str) -> None:
        self.actions.append(("type", text))

    def key(self, key: str) -> None:
        self.actions.append(("key", key))


class WindowsScreen:
    """The real screen: primary monitor only, downscaled screenshots."""

    def __init__(self, save_dir: str | None = None):
        import mss

        with mss.mss() as sct:
            mon = dict(sct.monitors[1])
        self._mon = mon
        self.real_size = (mon["width"], mon["height"])
        self.shot_size = shot_size_for(self.real_size)
        self._save_dir = save_dir
        self._n = 0

    def screenshot(self) -> bytes:
        import mss
        from PIL import Image

        with mss.mss() as sct:
            raw = sct.grab(self._mon)
        img = Image.frombytes("RGB", raw.size, raw.bgra, "raw", "BGRX").resize(self.shot_size)
        buf = io.BytesIO()
        img.save(buf, "PNG")
        data = buf.getvalue()
        if self._save_dir:
            import pathlib

            self._n += 1
            d = pathlib.Path(self._save_dir)
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{self._n:03d}.png").write_bytes(data)
        return data

    def click(self, x: int, y: int) -> None:
        import pyautogui

        pyautogui.click(self._mon["left"] + x, self._mon["top"] + y)

    def move(self, x: int, y: int) -> None:
        import pyautogui

        pyautogui.moveTo(self._mon["left"] + x, self._mon["top"] + y)

    def type(self, text: str) -> None:
        import pyautogui

        pyautogui.write(text, interval=0.02)

    def key(self, key: str) -> None:
        import pyautogui

        pyautogui.press("win" if key == "super" else key)


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()

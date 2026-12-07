"""The face page's split files, read as one text (#1780, #1715).

app.js, style.css, enrol.js, confirm-card.js, face-jarvis.js, face-lifelike.js and face.js were split into parts under
200 lines. Tests that check what one of them says read it through web_text(), which joins its parts in the order
web/index.html loads them, so a later move between parts doesn't need a test edit. test_web_split.py checks the
page loads every part in this order. The phone page's phone.js (#1860) is read in web/phone/index.html's order.
"""
import re
from pathlib import Path

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

# Each split file's parts, in load order; the file itself is the last part (first for style.css).
PARTS = {
    "app.js": ["app-face.js", "app-theme.js", "app-timers.js", "app-sand.js", "app-memory.js", "app-audio.js",
               "app-state.js", "app-messages.js", "app-fps.js", "app-keys.js", "app-demo.js", "app.js"],
    "style.css": ["style.css", "style-overlays.css", "style-sleep.css", "style-timers.css"],
    "enrol.js": ["enrol-model.js", "enrol.js"],
    "confirm-card.js": ["confirm-strip.js", "confirm-card.js"],
    "face-jarvis.js": ["face-jarvis-draw.js", "face-jarvis.js"],
    "face-lifelike.js": ["face-lifelike-draw.js", "face-lifelike.js"],
    # The contour face (#1715): face-tokens.js makes the namespace the other parts and face.js share.
    "face.js": ["face-tokens.js", "face-shape.js", "face-lines.js", "face-land.js", "face-pace.js", "face-motion.js",
                "face-figure.js", "face-contours.js", "face-glow.js", "face-spray.js", "face-land-draw.js", "face.js"],
}


def phone_parts() -> list[Path]:
    """web/phone/phone.js's parts (#1860): its phone-*.js files and itself, in web/phone/index.html's order."""
    page = (WEB_DIR / "phone" / "index.html").read_text(encoding="utf-8")
    return [WEB_DIR / "phone" / name for name in re.findall(r'<script src="/static/(phone(?:-[\w-]+)?\.js)">', page)]


def web_parts(name: str) -> list[Path]:
    """The files `name` (a path under web/) is made of, in load order: just itself if it wasn't split."""
    if name == "phone/phone.js":
        return phone_parts()
    return [WEB_DIR / part for part in PARTS.get(name, [name])]


def web_text(name: str) -> str:
    return "\n".join(path.read_text(encoding="utf-8") for path in web_parts(name))

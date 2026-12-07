"""The HQ page's own scripts, read as one text (#1627), and its own styles the same way (#1771).

hq.js is being split into hq-core.js plus one hq-<tab>.js per tab. Tests that check what the page's code says read it
through hq_js(), so a later split moves code between files without editing a test. Keep this list and
tests/hq_files.js in step (test_hq_page.py compares them).
"""
from pathlib import Path

HQ = Path(__file__).resolve().parent.parent / "dashboard" / "hq"
# scripts that are their own module, not part of the split page code
STANDALONE = ("hq-range.js", "hq-levels.js", "hq-watch.js", "hq-gestures.js", "hq-hand.js",
              "hq-range-base.js", "hq-range-plots.js", "hq-watch-base.js", "hq-watch-sections.js", "hq-watch-charts.js",
              "hq-theme.js")


def hq_js_files() -> list[Path]:
    """hq-core.js first, then the tab files by name, then hq.js, which is whatever has not been split out yet."""
    # sort by name (case-sensitive, like JS .sort()); Path ordering ignores case on Windows
    tabs = sorted((p for p in HQ.glob("hq-*.js") if p.name != "hq-core.js" and p.name not in STANDALONE),
                  key=lambda p: p.name)
    return [HQ / "hq-core.js", *tabs, HQ / "hq.js"]


def hq_js() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in hq_js_files())


# the page's own styles, split out of hq.css (#1771), in the order index.html links them
HQ_CSS = ("hq.css", "hq-map.css", "hq-tabs.css")


def hq_css() -> str:
    return "\n".join((HQ / name).read_text(encoding="utf-8") for name in HQ_CSS)

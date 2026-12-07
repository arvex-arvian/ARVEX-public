"""docs/explainer/: the style preview and storyboard for the beginner video (#1494).

The preview must open offline (no scripts, no network), and the storyboard must stay short, plain and in step
with the HQ tabs that really exist. Nothing here needs a browser.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "docs" / "explainer"
PREVIEW = DIR / "preview_v1.html"
STORYBOARD = DIR / "storyboard.md"
HQ = ROOT / "dashboard" / "hq" / "index.html"
MAX_CAPTION_WORDS = 15


def _tables(text: str) -> list[tuple[list[str], list[list[str]]]]:
    """Every Markdown table as (header cells, body rows), skipping the --- line."""
    tables: list[tuple[list[str], list[list[str]]]] = []
    rows: list[list[str]] = []
    for line in text.splitlines() + [""]:
        if line.startswith("|"):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
        elif rows:
            tables.append((rows[0], rows[2:]))
            rows = []
    return tables


def _scenes(text: str) -> list[dict[str, str]]:
    scenes = []
    for head, body in _tables(text):
        if head[:2] == ["#", "Sec"]:
            scenes.extend(dict(zip(head, row, strict=True)) for row in body)
    return scenes


def test_preview_opens_offline() -> None:
    html = PREVIEW.read_text(encoding="utf-8").lower()
    assert "<script" not in html
    assert "@import" not in html
    assert not re.search(r"(src|href)\s*=\s*[\"']?(https?:)?//", html)
    assert not re.search(r"url\(\s*[\"']?(https?:)?//", html)


def test_preview_has_three_labelled_styles_with_the_same_scene() -> None:
    html = PREVIEW.read_text(encoding="utf-8")
    for label in ("A ·", "B ·", "C ·"):
        assert label in html
    sections = re.findall(r'<section class="option [abc]".*?</section>', html, re.S)
    assert len(sections) == 3
    captions = [re.findall(r'<span class="b\d">(.*?)</span>', s) for s in sections]
    assert len(captions[0]) == 4
    assert captions[0] == captions[1] == captions[2]


def test_scene_lengths_fit_the_brief() -> None:
    scenes = _scenes(STORYBOARD.read_text(encoding="utf-8"))
    assert scenes
    for s in scenes:
        assert 5 <= int(s["Sec"]) <= 8, s
    assert sum(int(s["Sec"]) for s in scenes) <= 4 * 60


def test_every_caption_is_short() -> None:
    scenes = _scenes(STORYBOARD.read_text(encoding="utf-8"))
    for s in scenes:
        words = s["Caption"].split()
        assert 0 < len(words) <= MAX_CAPTION_WORDS, (s["#"], len(words))


def test_hq_tour_covers_each_real_tab_in_order() -> None:
    real = re.findall(r'<button[^>]*data-t="[^"]+"[^>]*>([^<]+)</button>', HQ.read_text(encoding="utf-8"))
    assert real
    tour = [s["Tab"] for s in _scenes(STORYBOARD.read_text(encoding="utf-8")) if s.get("Tab", "").isupper()]
    assert tour == real


def test_nothing_private_in_the_explainer() -> None:
    for path in (PREVIEW, STORYBOARD):
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".html":  # only what shows on screen: SVG numbers like viewBox="0 0 640 360" aren't text
            text = re.sub(r"<[^>]*>", " ", re.sub(r"<style>.*?</style>", " ", text, flags=re.S))
        assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text), path
        assert not re.search(r"\+?\d[\d -]{8,}\d", text), path
        assert not re.search(r"\.ts\.net|tailscale|\bsk-[a-z0-9]", text, re.I), path

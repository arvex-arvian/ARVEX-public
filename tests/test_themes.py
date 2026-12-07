"""arvex/themes.py (#1239): the theme palettes' one home, and the preview's copy in web/app-demo.js matches it."""
import re
from pathlib import Path

from arvex import themes

DEMO = Path(__file__).resolve().parent.parent / "web" / "app-demo.js"


def demo_palettes() -> dict[str, list[str]]:
    text = DEMO.read_text(encoding="utf-8")
    block = text[text.index("const PREVIEW_THEMES"):text.index("}).map(")]
    rows = re.findall(r'"([a-z-]+)":\s*\[([^\]]+)\]', block)
    return {key: re.findall(r'"(#[0-9a-f]{6})"', hexes) for key, hexes in rows}


def test_four_starter_themes_with_valid_palettes():
    assert [t.key for t in themes.THEMES] == ["blue-green", "blue-purple", "burgundy-gold", "white-rose"]
    for theme in themes.THEMES:
        assert themes.valid(theme.palette), theme.key


def test_preview_copy_matches_the_one_home():
    copy = demo_palettes()
    assert list(copy) == [t.key for t in themes.THEMES]
    for theme in themes.THEMES:
        assert copy[theme.key] == [theme.palette[slot] for slot in themes.SLOTS], theme.key


def test_thinking_stays_warm_and_backgrounds_near_black():
    for theme in themes.THEMES:
        r, g, b = (int(theme.palette["think"][i:i + 2], 16) for i in (1, 3, 5))
        assert r > b and r >= 200, theme.key  # amber reads as "wait" in every theme
        assert max(int(theme.palette["background"][i:i + 2], 16) for i in (1, 3, 5)) <= 0x20, theme.key


def test_find_by_spoken_name():
    assert themes.find("ARVEX, blue and green theme").key == "blue-green"
    assert themes.find("switch to the green & blue theme please").key == "blue-green"
    assert themes.find("Burgundy-Gold theme").key == "burgundy-gold"
    assert themes.find("maroon and gold").key == "burgundy-gold"
    assert themes.find("white rose theme").key == "white-rose"
    assert themes.find("blue and purple").key == "blue-purple"
    assert themes.find("red theme") is None
    assert themes.find("blue") is None


def test_get_and_names():
    assert themes.get("white-rose").name == "White and rose"
    assert themes.get("nope") is None
    assert themes.names() == ["Blue and green", "Blue and purple", "Burgundy and gold", "White and rose"]


def test_message_shapes():
    on = themes.message(themes.get("blue-green"))
    assert on == {"type": "theme", "name": "Blue and green", "palette": themes.get("blue-green").palette}
    on["palette"]["primary"] = "#000000"  # a copy, so a caller can't change the theme
    assert themes.get("blue-green").palette["primary"] == "#1f8cf0"
    assert themes.message(None) == {"type": "theme", "name": None, "palette": None}


def test_valid_rejects_bad_palettes():
    good = dict(themes.get("blue-green").palette)
    assert themes.valid(good)
    assert not themes.valid({**good, "primary": "#FFF"})
    assert not themes.valid({**good, "primary": good["primary"] + chr(10)})  # app-theme.js rejects it too (#2195)
    assert not themes.valid({**good, "extra": "#000000"})
    assert not themes.valid({k: v for k, v in good.items() if k != "glow"})
    assert not themes.valid(None)

"""The three listing images (#864): exact sizes, they open, and the title is never cut off. Needs Pillow only."""

import pytest

pytest.importorskip("PIL")

from PIL import Image, ImageDraw  # noqa: E402

from arvex.shop import covers  # noqa: E402
from arvex.shop.listing import Facts, Listing  # noqa: E402


@pytest.fixture
def facts():
    return Facts("excel-budget-planner", "Monthly Budget Planner (Excel)", "A one-workbook monthly budget.",
                 ["Budget sheet", "Savings sheet"], 9.0, "EXCEL TEMPLATE")


def item(title="Monthly Budget Planner - Excel Template"):
    return Listing(title, "d" * 300, ["a", "b", "c"], 9.0, "template")


@pytest.mark.parametrize("title", [
    "Budget", "Monthly Budget Planner - Excel Template With Charts And A Savings Goal Tracker For Home Use 2026",
    "Supercalifragilisticexpialidocious" * 2, "Ünïcödé ✓ Title",
])
def test_images_have_the_right_size_and_open(tmp_path, facts, title):
    paths = covers.make_covers(item(title), facts, tmp_path)
    assert [p.name for p in paths] == ["cover.png", "thumbnail.png", "preview.png"]
    for p in paths:
        with Image.open(p) as im:
            im.load()
            assert im.format == "PNG" and im.size == covers.SIZES[p.name]
    assert covers.SIZES == {"cover.png": (1280, 720), "thumbnail.png": (600, 600), "preview.png": (1280, 720)}


def ink_box(path):
    """Bounding box of the title-coloured pixels, and the image size."""
    ink = covers.STYLE["ink"]
    with Image.open(path) as im:
        rgb = im.convert("RGB")
        w, h = rgb.size
        px = rgb.load()
        hits = [(x, y) for y in range(h) for x in range(w)
                if all(abs(px[x, y][i] - ink[i]) <= 12 for i in range(3))]
    assert hits, "no title pixels"
    return min(x for x, _ in hits), min(y for _, y in hits), max(x for x, _ in hits), max(y for _, y in hits), w, h


@pytest.mark.parametrize("title", ["Budget", "Monthly Budget Planner - Excel Template", "A" * 80,
                                   ("Long Words Everywhere " * 4)[:80]])
@pytest.mark.parametrize("name", ["cover.png", "thumbnail.png"])
def test_title_text_stays_inside_the_margins(tmp_path, facts, title, name):
    covers.make_covers(item(title), facts, tmp_path)
    x0, y0, x1, y1, w, h = ink_box(tmp_path / name)
    margin = covers.TITLE_FIT[name][3]
    assert x0 >= margin - 2 and x1 <= w - margin + 2  # nothing cut off at the sides
    assert 0 < y0 and y1 < h - covers.STYLE["frame_inset"]


@pytest.mark.parametrize("name", list(covers.TITLE_FIT))
@pytest.mark.parametrize("text", ["Hi", "word " * 16, "Z" * 40, "Mmmm " * 15 + "Wwwwwwwwwwwwwwwwwwwwwwwwwww"])
def test_fit_title_measures_with_the_loaded_font(name, text):
    draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    big, small, max_lines, margin = covers.TITLE_FIT[name]
    width = covers.SIZES[name][0] - 2 * margin
    font, lines = covers.fit_title(draw, text.strip(), (width, max_lines), big, small)
    assert 1 <= len(lines) <= max_lines
    assert small <= font.size <= big
    for line in lines:
        left, _, right, _ = draw.textbbox((0, 0), line, font=font)
        assert right - left <= width


def test_fit_title_prefers_the_biggest_size_that_fits():
    draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    font, lines = covers.fit_title(draw, "Hi", (1000, 2), 112, 56)
    assert font.size == 112 and lines == ["Hi"]


def test_fit_title_cuts_with_dots_at_the_smallest_size():
    draw = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    font, lines = covers.fit_title(draw, "word " * 60, (400, 2), 60, 40)
    assert font.size == 40 and len(lines) == 2 and lines[-1].endswith("...")


def test_preview_with_many_features_is_made(tmp_path, facts):
    many = Facts(facts.id, facts.title, "", [f"Part {i}" for i in range(12)], None, "PDF GUIDE")
    covers.make_covers(item(), many, tmp_path)
    with Image.open(tmp_path / "preview.png") as im:
        assert im.size == (1280, 720)


def test_images_are_the_same_for_the_same_product(tmp_path, facts):
    for sub in ("a", "b"):
        (tmp_path / sub).mkdir()
        covers.make_covers(item(), facts, tmp_path / sub)
    for name in covers.SIZES:
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()

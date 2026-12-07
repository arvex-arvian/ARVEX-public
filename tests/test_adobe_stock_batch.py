"""Adobe Stock batch 1 (#1087): the CSV, the SVG sources, the preview page and the make-the-JPEGs step."""

import csv
import importlib.util
import io
import itertools
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
BATCH = ROOT / "dilshans-requests" / "earning" / "2026-10-29-adobe-stock-illustrations"
RESEARCH = ROOT / "dilshans-requests" / "earning" / "2026-10-29-adobe-stock-launch-research" / "README.md"
SVG_NS = "{http://www.w3.org/2000/svg}"
FORBIDDEN_TAGS = {"text", "tspan", "textPath", "image", "foreignObject", "script", "use", "a", "style"}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.\w+")

BRANDS = (
    "aws", "amazon", "azure", "microsoft", "google", "gcp", "docker", "kubernetes", "k8s", "helm", "github", "gitlab",
    "bitbucket", "jenkins", "terraform", "ansible", "prometheus", "grafana", "datadog", "splunk", "openshift",
    "red hat", "ibm", "oracle", "vmware", "cloudflare", "akamai", "lambda", "finops", "slack", "jira", "atlassian",
)


def load_make_jpegs():
    spec = importlib.util.spec_from_file_location("make_jpegs", BATCH / "make_jpegs.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rows():
    with (BATCH / "metadata.csv").open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def keywords(row):
    return [k.strip() for k in row["Keywords"].split(",")]


def svgs():
    return sorted((BATCH / "svg").glob("*.svg"))


# --- metadata.csv ----------------------------------------------------------------
def test_csv_has_adobes_columns_and_one_row_per_svg():
    with (BATCH / "metadata.csv").open(encoding="utf-8", newline="") as f:
        assert next(csv.reader(f)) == ["Filename", "Title", "Keywords", "Category"]
    assert [r["Filename"] for r in rows()] == [p.stem + ".jpg" for p in svgs()]
    assert len(rows()) == 20


def test_titles_are_short_unique_plain_and_free_of_ai_and_our_names():
    titles = [r["Title"] for r in rows()]
    assert len(set(t.lower() for t in titles)) == len(titles)
    for title in titles:
        assert 0 < len(title) <= 70, title
        assert re.fullmatch(r"[A-Za-z ]+", title), title  # plain words, no symbols or numbers
        assert not re.search(r"\b(ai|claude|arvex)\b", title, re.IGNORECASE), title


def test_25_to_49_unique_keywords_and_category_technology():
    for row in rows():
        words = keywords(row)
        assert 25 <= len(words) <= 49, row["Filename"]
        assert all(words) and len(set(words)) == len(words), row["Filename"]
        assert all(w == w.lower() for w in words), row["Filename"]
        assert row["Category"] == "19", row["Filename"]  # Adobe's number for Technology
        assert not re.search(r"\b(ai|claude|arvex|vector)\b", row["Keywords"], re.IGNORECASE), row["Filename"]


def test_no_brand_or_product_names_in_the_art_titles_keywords_or_preview():
    for path in [*BATCH.rglob("*.svg"), BATCH / "metadata.csv", BATCH / "preview.html"]:
        text = path.read_text(encoding="utf-8").lower()
        for brand in BRANDS:
            assert not re.search(rf"\b{brand}\b", text), f"{brand} in {path.name}"


def test_nothing_private_or_linking_out_in_what_goes_to_adobe():
    for path in [*BATCH.rglob("*.svg"), BATCH / "metadata.csv", BATCH / "preview.html"]:
        text = path.read_text(encoding="utf-8")
        assert "http://" not in text.replace("http://www.w3.org/2000/svg", "") and "https://" not in text, path.name
        assert not EMAIL.search(text) and "arvex" not in text.lower(), path.name
    for path in (BATCH / "README.md", RESEARCH):
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"(US)?\$\s?\d|\bAUD\s?\d|\d\s?(dollars|cents)\b", text), path.name  # no money figures
        assert "github.com" not in text.lower() and not EMAIL.search(text), path.name


# --- the SVG sources ----------------------------------------------------------------
def test_each_svg_is_16_by_9_with_no_text_images_scripts_or_links():
    assert len(svgs()) == 20
    for path in svgs():
        root = ET.parse(path).getroot()
        assert root.tag == f"{SVG_NS}svg" and root.get("viewBox") == "0 0 1600 900", path.name
        tags = {el.tag.removeprefix(SVG_NS) for el in root.iter()}
        assert not tags & FORBIDDEN_TAGS, path.name
        for el in root.iter():
            assert not any("href" in name for name in el.attrib), path.name


def shapes(path):
    """Each drawn shape's geometry, ignoring colour: two recolours or crops of one picture share these."""
    keep = ("d", "points", "x", "y", "width", "height", "cx", "cy", "r", "rx", "ry", "transform")
    out = set()
    for el in ET.parse(path).getroot().iter():
        geometry = tuple((k, el.get(k)) for k in keep if el.get(k) is not None)
        if geometry:
            out.add((el.tag, geometry))
    return out


def test_no_two_images_are_recolours_or_crops_of_each_other():
    found = {p.name: shapes(p) for p in svgs()}
    for (a, sa), (b, sb) in itertools.combinations(found.items(), 2):
        shared = len(sa & sb) / min(len(sa), len(sb))
        assert shared < 0.3, f"{a} and {b} share {shared:.0%} of their shapes"


def test_the_shape_check_catches_a_recolour(tmp_path):
    original = svgs()[0]
    recolour = tmp_path / "recolour.svg"
    recolour.write_text(original.read_text(encoding="utf-8").replace("#2a4fc9", "#e5484d"), encoding="utf-8")
    assert shapes(recolour) == shapes(original)


# --- preview.html and README --------------------------------------------------------
class Cards(HTMLParser):
    def __init__(self):
        super().__init__()
        self.cards, self.meta, self.srcs = [], [], []
        self._field = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "article":
            self.cards.append({"file": a.get("data-file")})
        elif tag == "img":
            self.cards[-1]["img"] = a.get("src")
        elif tag == "meta":
            self.meta.append(a)
        elif tag == "h2":
            self._field = "title"
        elif tag == "p" and a.get("class") in ("subject", "kw"):
            self._field = a["class"]
        for name in ("src", "href"):
            if name in a:
                self.srcs.append(a[name])

    def handle_data(self, data):
        if self._field and data.strip():
            self.cards[-1][self._field] = data.strip()
            self._field = None


def readme_subjects():
    text = (BATCH / "README.md").read_text(encoding="utf-8")
    table = re.findall(r"^\| (\d+) \| ([^|]+) \| [^|]+ \| ([\w-]+) \|$", text, re.MULTILINE)
    return {f"{stem}.jpg": subject.strip() for _, subject, stem in table}


def test_preview_shows_every_image_with_its_title_first_ten_keywords_and_subject():
    page = Cards()
    page.feed((BATCH / "preview.html").read_text(encoding="utf-8"))
    by_file = {c["file"]: c for c in page.cards}
    subjects = readme_subjects()
    assert list(by_file) == [r["Filename"] for r in rows()]
    for row in rows():
        card = by_file[row["Filename"]]
        assert card["title"] == row["Title"]
        assert card["kw"] == ", ".join(keywords(row)[:10])
        assert card["subject"] == subjects[row["Filename"]]
        assert (BATCH / card["img"]).is_file()
    assert {"name": "viewport", "content": "width=device-width, initial-scale=1"} in page.meta
    assert all(not s.startswith(("http:", "https:", "//")) for s in page.srcs)  # opens offline


def test_readme_subject_table_has_twenty_different_subjects():
    subjects = readme_subjects()
    assert sorted(subjects) == sorted(r["Filename"] for r in rows())
    assert len(set(s.lower() for s in subjects.values())) == 20


def test_readme_has_the_disclosure_boxes_and_links_the_launch_research():
    text = (BATCH / "README.md").read_text(encoding="utf-8")
    assert '"Created using generative AI tools"' in text
    assert "People and Property are fictional" in text
    assert "](../2026-10-29-adobe-stock-launch-research/README.md)" in text
    assert RESEARCH.is_file()


# --- make_jpegs.py ----------------------------------------------------------------
def png(path, size):
    from PIL import Image

    Image.new("RGB", size, (40, 90, 200)).save(path)


def test_to_jpeg_writes_a_4000_by_2250_srgb_jpeg(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image, ImageCms

    mj = load_make_jpegs()
    png(tmp_path / "a.png", (4000, 2250))
    mj.to_jpeg(tmp_path / "a.png", tmp_path / "a.jpg")
    with Image.open(tmp_path / "a.jpg") as img:
        assert img.format == "JPEG" and img.mode == "RGB" and img.size == (4000, 2250)
        assert img.size[0] * img.size[1] >= 4_000_000
        profile = ImageCms.ImageCmsProfile(io.BytesIO(img.info["icc_profile"]))
        assert "srgb" in ImageCms.getProfileDescription(profile).lower()
    assert (tmp_path / "a.jpg").stat().st_size < 45 * 1024 * 1024


def test_to_jpeg_refuses_a_wrong_size_and_leaves_no_file(tmp_path):
    pytest.importorskip("PIL")
    mj = load_make_jpegs()
    png(tmp_path / "small.png", (800, 450))
    with pytest.raises(mj.RenderError, match="800 x 450"):
        mj.to_jpeg(tmp_path / "small.png", tmp_path / "small.jpg")
    assert not (tmp_path / "small.jpg").exists()


def test_to_jpeg_refuses_a_file_over_the_size_limit(tmp_path, monkeypatch):
    pytest.importorskip("PIL")
    mj = load_make_jpegs()
    monkeypatch.setattr(mj, "MAX_BYTES", 1000)
    png(tmp_path / "a.png", (4000, 2250))
    with pytest.raises(mj.RenderError, match="45 MB"):
        mj.to_jpeg(tmp_path / "a.png", tmp_path / "a.jpg")
    assert not (tmp_path / "a.jpg").exists()


def test_make_all_makes_one_jpeg_per_svg_with_the_csv_names(tmp_path):
    pytest.importorskip("PIL")
    mj = load_make_jpegs()
    made = mj.make_all(BATCH / "svg", tmp_path / "out", lambda svg, out: png(out, (4000, 2250)))
    assert [p.name for p in made] == [r["Filename"] for r in rows()]
    assert all(p.is_file() for p in made)


def test_make_all_stops_at_a_failed_render(tmp_path):
    mj = load_make_jpegs()

    def broken(svg, out):
        raise mj.RenderError(f"{svg.name}: the browser made no picture")

    with pytest.raises(mj.RenderError, match="01-delivery-pipeline.svg"):
        mj.make_all(BATCH / "svg", tmp_path / "out", broken)
    with pytest.raises(mj.RenderError, match="no SVG files"):
        mj.make_all(tmp_path, tmp_path / "out", broken)


def test_screenshot_reports_a_browser_that_wont_run_or_draws_nothing(tmp_path, monkeypatch):
    mj = load_make_jpegs()

    def no_run(*args, **kwargs):
        raise OSError("not found")

    monkeypatch.setattr(mj.subprocess, "run", no_run)
    with pytest.raises(mj.RenderError, match="didn't run"):
        mj.screenshot(tmp_path / "browser", BATCH / "svg" / "01-delivery-pipeline.svg", tmp_path / "a.png")
    monkeypatch.setattr(mj.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0))
    with pytest.raises(mj.RenderError, match="no picture"):
        mj.screenshot(tmp_path / "browser", BATCH / "svg" / "01-delivery-pipeline.svg", tmp_path / "a.png")


def test_main_says_what_to_do_when_no_browser_is_found(tmp_path, monkeypatch, capsys):
    mj = load_make_jpegs()
    monkeypatch.setattr(mj, "find_browser", lambda: None)
    assert mj.main(["--out", str(tmp_path)]) == 1
    assert "--browser" in capsys.readouterr().err
    assert mj.main(["--browser", str(tmp_path / "missing.exe"), "--out", str(tmp_path)]) == 1
    assert list(tmp_path.iterdir()) == []


def chromium():
    """The browser `make_jpegs.py` would use (Edge in Program Files on Windows), else Playwright's Chromium."""
    found = load_make_jpegs().find_browser()
    if found is not None:
        return found
    for exe in sorted(Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux*/chrome"), reverse=True):
        return exe
    return None


def test_the_real_browser_test_finds_edge_where_make_jpegs_finds_it(tmp_path, monkeypatch):
    """Edge on Windows isn't on PATH; the real-browser test must still find it, or it skips on the PC."""
    edge = tmp_path / "msedge.exe"
    edge.touch()
    mj = load_make_jpegs()
    monkeypatch.setattr(mj, "find_browser", lambda: edge)
    monkeypatch.setitem(globals(), "load_make_jpegs", lambda: mj)
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    assert chromium() == edge


def test_a_real_browser_renders_an_svg_to_a_full_size_jpeg(tmp_path):
    """The real step, when a Chromium browser is installed (Edge on Dilshan's PC)."""
    pytest.importorskip("PIL")
    from PIL import Image

    browser = chromium()
    if browser is None:
        pytest.skip("no Chromium browser installed")
    mj = load_make_jpegs()
    svg = BATCH / "svg" / "14-cloud-security-firewall.svg"
    mj.screenshot(browser, svg, tmp_path / "a.png")
    mj.to_jpeg(tmp_path / "a.png", tmp_path / "a.jpg")
    with Image.open(tmp_path / "a.jpg") as img:
        assert img.size == (4000, 2250)
        assert img.getpixel((2000, 1125)) != img.getpixel((10, 10))  # the art was drawn, not a blank page

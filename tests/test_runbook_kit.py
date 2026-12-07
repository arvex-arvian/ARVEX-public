import re
import zipfile
from pathlib import Path

import scripts.build_runbook_kit as kit
from scripts.build_runbook_kit import build, main, md_to_html

KIT = kit.KIT
RESEARCH = KIT.parent / "2026-10-30-runbook-kit-launch-research" / "README.md"
TEMPLATES = ["incident-response-runbook", "severity-matrix", "on-call-handover-checklist",
             "status-update-templates", "blameless-postmortem-template"]


def kit_files() -> list[Path]:
    return sorted(KIT.rglob("*.md")) + [RESEARCH]  # the PDFs are built from the Markdown


def test_md_to_html_covers_the_notion_subset():
    page = md_to_html(
        "# Title\n\nSome **bold** and `code`.\n\n- one\n- two\n\n- [ ] tick me\n- [x] done\n\n"
        "1. first\n2. second\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n",
        "Title",
    )
    assert "<h1>Title</h1>" in page
    assert "<strong>bold</strong>" in page and "<code>code</code>" in page
    assert "<ul><li>one</li><li>two</li></ul>" in page
    assert '<ul class="check"><li>&#9744; tick me</li><li>&#9745; done</li></ul>' in page
    assert "<ol><li>first</li><li>second</li></ol>" in page
    assert "<thead><tr><th>A</th><th>B</th></tr></thead><tbody><tr><td>1</td><td>2</td></tr></tbody>" in page
    assert "---" not in page


def test_md_to_html_keeps_upper_case_ticks_and_no_bold_in_code():
    page = md_to_html("- [X] done\n- [ ] todo\n\nSee `**x**` and **y**.\n", "t")
    assert '<ul class="check"><li>&#9745; done</li><li>&#9744; todo</li></ul>' in page
    assert "<code>**x**</code>" in page and "<strong>y</strong>" in page


def test_md_to_html_escapes_raw_html():
    page = md_to_html("# <b>x</b>\n\n<script>alert(1)</script>\n\n| <i>c</i> |\n", "<t>")
    assert "<script>" not in page and "<b>x</b>" not in page and "<i>c</i>" not in page
    assert "&lt;script&gt;" in page and "<title>&lt;t&gt;</title>" in page


def test_checklist_after_bullets_is_its_own_list():
    page = md_to_html("- a\n- [ ] b\n", "t")
    assert "<ul><li>a</li></ul>" in page and '<ul class="check"><li>&#9744; b</li></ul>' in page


def test_build_prints_every_template_and_writes_no_html_beside_them(tmp_path, monkeypatch):
    (tmp_path / "a.md").write_text("# A\n", encoding="utf-8")
    (tmp_path / "b.md").write_text("# B\n", encoding="utf-8")
    seen = []

    def fake_export(html_path: Path, pdf_path: Path) -> Path:
        seen.append(html_path.read_text(encoding="utf-8"))
        pdf_path.write_bytes(b"%PDF")
        return pdf_path

    monkeypatch.setattr(kit, "export_pdf", fake_export)
    built, missed = build(tmp_path)
    assert [p.name for p in built] == ["a.pdf", "b.pdf"] and missed == []
    assert "<h1>A</h1>" in seen[0] and "<title>B</title>" in seen[1]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["a.md", "a.pdf", "b.md", "b.pdf"]


def test_main_fails_when_edge_writes_no_pdf_and_writes_no_zip(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "products"
    folder.mkdir()
    (folder / "a.md").write_text("# A\n", encoding="utf-8")
    monkeypatch.setattr(kit, "export_pdf", lambda html, pdf: None)
    target = tmp_path / "kit.zip"
    target.write_bytes(b"old zip from an earlier run")
    assert main(["--folder", str(folder), "--zip", str(target)]) == 1
    assert "No PDF for a.md" in capsys.readouterr().out
    assert not target.exists()


def test_main_zips_every_md_and_pdf_once_all_pdfs_are_built(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "products"
    folder.mkdir()
    for name in ("a", "b"):
        (folder / f"{name}.md").write_text(f"# {name}\n", encoding="utf-8")
    (folder / "notes.txt").write_text("not for sale", encoding="utf-8")

    def fake_export(html_path: Path, pdf_path: Path) -> Path:
        pdf_path.write_bytes(b"%PDF")
        return pdf_path

    monkeypatch.setattr(kit, "export_pdf", fake_export)
    target = tmp_path / "kit.zip"
    assert main(["--folder", str(folder), "--zip", str(target)]) == 0
    assert "Zip: kit.zip" in capsys.readouterr().out
    with zipfile.ZipFile(target) as zf:
        assert sorted(zf.namelist()) == ["a.md", "a.pdf", "b.md", "b.pdf"]
        assert zf.read("a.pdf") == b"%PDF"


def test_main_fails_on_missing_or_empty_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(kit, "export_pdf", lambda html, pdf: pdf)
    assert main(["--folder", str(tmp_path / "nope")]) == 2
    assert main(["--folder", str(tmp_path)]) == 2


def test_kit_has_the_five_templates_without_html():
    names = [p.stem for p in sorted(kit.PRODUCTS.glob("*.md"))]
    assert [n.split("-", 1)[1] for n in names] == TEMPLATES
    for md in kit.PRODUCTS.glob("*.md"):
        text = md.read_text(encoding="utf-8")
        assert not re.search(r"</?[a-zA-Z][^>]*>", text), md.name
        assert text.startswith("# ") and "| --- |" in text and "- [ ] " in text, md.name
        # md_to_html does not convert these, so they would print as raw Markdown.
        assert not re.search(r"^####|^[ \t]+([-*]|\d+\.)\s|\\\|", text, re.MULTILINE), md.name


def test_kit_templates_render_with_no_markdown_left():
    for md in kit.PRODUCTS.glob("*.md"):
        page = md_to_html(md.read_text(encoding="utf-8"), md.stem)
        assert "<table>" in page and "&#9744;" in page, md.name
        assert not re.search(r"\| ---|- \[ \]|\*\*|^#", page, re.MULTILINE), md.name


def test_etsy_title_and_tags_fit_etsy_limits():
    etsy = (KIT / "listing.md").read_text(encoding="utf-8").split("## Etsy")[1].split("## Notion")[0]
    title = etsy.split("**Title (140 characters max)**")[1].strip().splitlines()[0]
    tags = etsy.split("**Tags (13, each 20 characters max):**")[1].strip().splitlines()[0].split(", ")
    assert len(title) <= 140
    assert len(tags) == 13 and all(len(t) <= 20 for t in tags)


def test_listing_discloses_ai_and_names_no_tool():
    listing = (KIT / "listing.md").read_text(encoding="utf-8")
    assert listing.count("Built with AI tools") >= 3  # Gumroad, Etsy, Notion
    for site in ("## Gumroad", "## Etsy", "## Notion"):
        assert site in listing
    for path in kit_files():
        if path.name != "README.md" or path.parent != KIT:
            assert not re.search(r"claude|arvex", path.read_text(encoding="utf-8"), re.IGNORECASE), path


def test_cover_brief_has_every_size_and_no_links():
    brief = (KIT / "cover-brief.md").read_text(encoding="utf-8")
    for size in ("1280 x 720", "600 x 600", "2000 x 1500", "1200 x 630"):
        assert size in brief
    assert "http" not in brief


def test_kit_has_nothing_private():
    secret = re.compile(
        r"[\w.+-]+@[\w-]+\.[\w.]+|sk-[A-Za-z0-9]{8,}|gh[pousr]_[A-Za-z0-9]{8,}|AKIA[0-9A-Z]{12,}"
        r"|[0-9a-f]{32,}|https?://", re.IGNORECASE)
    for path in kit_files():
        assert not secret.search(path.read_text(encoding="utf-8")), path

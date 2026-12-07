r"""Runbook kit PDFs: prints each Markdown template in the kit's `products/` folder to a PDF (#1075).

The Markdown is the Notion-ready source; this turns the small subset it uses (headings, paragraphs,
lists, checkboxes, tables, **bold**, `code`) into plain HTML and prints it with `arvex.shop.pdf`,
which needs Microsoft Edge on Windows. Anything outside that subset (`####` headings, indented or
nested list items, `\|` inside a table cell) is not converted, so the templates must not use it; a
test checks this. The HTML goes to a temp folder, so only the PDFs land next to the Markdown.
Once every PDF is built it also writes the upload zip (the `.md` and `.pdf` files). No network, no AI.

    python scripts/build_runbook_kit.py           # build the PDFs on the Windows PC
    python scripts/build_runbook_kit.py --folder <kit>/products
"""

from __future__ import annotations

import argparse
import html
import logging
import re
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from arvex.shop.pdf import export_pdf  # noqa: E402

log = logging.getLogger(__name__)

KIT = Path(__file__).resolve().parent.parent / "dilshans-requests" / "earning" / "2026-10-30-runbook-kit"
PRODUCTS = KIT / "products"
ZIP = KIT / "incident-oncall-kit.zip"

_CSS = (
    "body{font-family:Segoe UI,Arial,sans-serif;max-width:46em;margin:2em auto;line-height:1.45;color:#111}"
    "h1{border-bottom:2px solid #333;padding-bottom:.2em}h2{margin-top:1.6em}"
    "table{border-collapse:collapse;width:100%;margin:1em 0}th,td{border:1px solid #999;padding:.35em .5em;"
    "text-align:left;vertical-align:top}th{background:#eee}ul.check{list-style:none;padding-left:1em}"
    "code{background:#f2f2f2;padding:0 .2em}tr{page-break-inside:avoid}"
)
_HEADING = re.compile(r"^(#{1,3})\s+(.*)$")
_CHECK = re.compile(r"^[-*]\s+\[([ xX])\]\s+(.*)$")
_BULLET = re.compile(r"^[-*]\s+(.*)$")
_NUMBER = re.compile(r"^\d+\.\s+(.*)$")
_TABLE_RULE = re.compile(r"^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?$")


def inline(text: str) -> str:
    """Escape `text`, then turn **bold** and `code` into tags."""
    parts = re.split(r"`([^`]+)`", html.escape(text, quote=False))
    # Odd parts are code spans: no bold inside them.
    return "".join(
        f"<code>{part}</code>" if n % 2 else re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", part)
        for n, part in enumerate(parts)
    )


def _cells(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


def md_to_html(text: str, title: str) -> str:
    """A whole printable HTML page for the Markdown `text`. Raw HTML in the input is shown as text."""
    body: list[str] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].rstrip()
        if not line.strip():
            i += 1
            continue
        if m := _HEADING.match(line):
            level = len(m.group(1))
            body.append(f"<h{level}>{inline(m.group(2))}</h{level}>")
            i += 1
        elif line.lstrip().startswith("|"):
            rows = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                rows.append(lines[i])
                i += 1
            head, rest = rows[0], [r for r in rows[1:] if not _TABLE_RULE.match(r.strip())]
            th = "".join(f"<th>{inline(c)}</th>" for c in _cells(head))
            trs = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in _cells(r)) + "</tr>" for r in rest)
            body.append(f"<table><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table>")
        elif _CHECK.match(line) or _BULLET.match(line) or _NUMBER.match(line):
            kind = "check" if _CHECK.match(line) else "ul" if _BULLET.match(line) else "ol"
            pattern = {"check": _CHECK, "ul": _BULLET, "ol": _NUMBER}[kind]
            items = []
            while i < len(lines) and (m := pattern.match(lines[i].rstrip())):
                if kind == "ul" and _CHECK.match(lines[i].rstrip()):
                    break  # a checklist right after a bullet list starts its own list
                if kind == "check":
                    mark = "&#9744; " if m.group(1) == " " else "&#9745; "
                    items.append(f"<li>{mark}{inline(m.group(2))}</li>")
                else:
                    items.append(f"<li>{inline(m.group(1))}</li>")
                i += 1
            tag = "ol" if kind == "ol" else "ul"
            cls = ' class="check"' if kind == "check" else ""
            body.append(f"<{tag}{cls}>{''.join(items)}</{tag}>")
        else:
            para = []
            while i < len(lines) and lines[i].strip() and not _starts_block(lines[i].rstrip()):
                para.append(lines[i].strip())
                i += 1
            body.append(f"<p>{inline(' '.join(para))}</p>")
    return (
        f'<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
        f"<style>{_CSS}</style></head><body>\n" + "\n".join(body) + "\n</body></html>"
    )


def _starts_block(line: str) -> bool:
    return bool(_HEADING.match(line) or line.lstrip().startswith("|") or _BULLET.match(line) or _NUMBER.match(line))


def _title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        if m := _HEADING.match(line):
            return m.group(2).strip()
    return fallback


def build(folder: Path) -> tuple[list[Path], list[Path]]:
    """Print every `*.md` in `folder` to a PDF beside it. Returns (built PDFs, Markdown files with no PDF)."""
    built: list[Path] = []
    missed: list[Path] = []
    with tempfile.TemporaryDirectory(prefix="arvex-kit-") as tmp:
        for md in sorted(folder.glob("*.md")):
            text = md.read_text(encoding="utf-8")
            page = Path(tmp) / f"{md.stem}.html"
            page.write_text(md_to_html(text, _title(text, md.stem)), encoding="utf-8")
            pdf = export_pdf(page, md.with_suffix(".pdf"))
            (built if pdf else missed).append(pdf or md)
    return built, missed


def write_zip(folder: Path, target: Path) -> Path:
    """Zip every `*.md` and `*.pdf` in `folder` into `target`, flat, with no folders inside."""
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted([*folder.glob("*.md"), *folder.glob("*.pdf")]):
            zf.write(path, path.name)
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--folder", type=Path, default=PRODUCTS, help="folder of Markdown templates")
    parser.add_argument("--zip", type=Path, default=ZIP, help="where to write the upload zip")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    if not args.folder.is_dir():
        print(f"No such folder: {args.folder}")
        return 2
    built, missed = build(args.folder)
    for pdf in built:
        print(f"PDF: {pdf.name}")
    for md in missed:
        print(f"No PDF for {md.name} (needs Microsoft Edge on Windows)")
    if not built and not missed:
        print("No Markdown files found.")
        return 2
    if missed:
        args.zip.unlink(missing_ok=True)  # an older zip must not ship with stale or missing PDFs
        return 1
    print(f"Zip: {write_zip(args.folder, args.zip).name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

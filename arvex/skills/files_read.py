"""Reading text out of a .txt, .md, .pdf or .docx for the file skill (#1745: moved out of files.py)."""

from __future__ import annotations

import re
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from xml.etree import ElementTree

from .files_words import DAMAGED, MAX_PDF_PAGES, NOT_READABLE_TYPE, PROTECTED, READABLE, SCANNED, TOO_BIG

# --- reading text out of a file ---------------------------------------------------------------

class Unreadable(Exception):
    """A file ARVEX can't read, with the sentence to say about it."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class Extract:
    text: str
    trimmed: bool
    pages_read: int | None = None
    pages_total: int | None = None


def _trim(text: str, budget: int) -> tuple[str, bool]:
    """Squeeze blank space, then keep the start, cut at the last paragraph or sentence break."""
    text = re.sub(r"[^\S\n]+", " ", text)
    text = re.sub(r" ?\n ?", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) <= budget:
        return text, False
    cut = text[:budget]
    for sep in ("\n\n", ". ", "\n"):
        at = cut.rfind(sep)
        if at > budget // 2:
            return cut[:at + len(sep)].strip(), True
    return cut, True


def _decode(raw: bytes, clipped: bool) -> str:
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    if b"\0" in raw[:4096]:
        raise Unreadable(DAMAGED)  # a binary file with a text name
    for drop in range(4 if clipped else 1):  # the cut may fall inside a multi-byte character
        try:
            return raw[:len(raw) - drop].decode("utf-8-sig")
        except UnicodeDecodeError:
            continue
    return raw.decode("cp1252", errors="replace")


def _extract_plain(path: Path, budget: int, cancelled: Callable[[], bool]) -> Extract:
    with open(path, "rb") as f:
        raw = f.read(budget * 4 + 1)
    clipped = len(raw) > budget * 4
    text, trimmed = _trim(_decode(raw[:budget * 4], clipped), budget)
    return Extract(text, trimmed or clipped)


class _Capped:
    """A read-only stream that fails past a size, whatever the zip header claims."""

    def __init__(self, stream, limit: int) -> None:
        self.stream, self.left = stream, limit

    def read(self, n: int = -1) -> bytes:
        data = self.stream.read(n)
        self.left -= len(data)
        if self.left < 0:
            raise Unreadable(TOO_BIG)
        return data


def _extract_docx(path: Path, budget: int, cancelled: Callable[[], bool]) -> Extract:
    from . import files  # MAX_DOCX_XML_BYTES read on the old module, where tests patch it (#1745)
    parts: list[str] = []
    size = 0
    trimmed = False
    with zipfile.ZipFile(path) as z:
        info = z.getinfo("word/document.xml")  # KeyError when it isn't a Word file: damaged
        if info.file_size > files.MAX_DOCX_XML_BYTES:
            raise Unreadable(TOO_BIG)
        with z.open(info) as raw:
            stream = _Capped(raw, files.MAX_DOCX_XML_BYTES)
            if b"<!DOCTYPE" in stream.read(4096):  # real Word files have none; it opens entity tricks
                raise Unreadable(DAMAGED)
        with z.open(info) as raw:
            # Bandit B314: the input is size-capped, the stdlib parser never fetches external entities,
            # and expat (Python 3.10+) limits entity expansion, so a crafted DTD can't blow up memory
            for _, elem in ElementTree.iterparse(_Capped(raw, files.MAX_DOCX_XML_BYTES), events=("end",)):  # nosec B314
                kind = elem.tag.rsplit("}", 1)[-1]
                piece = {"t": elem.text or "", "tab": "\t", "br": "\n", "cr": "\n", "p": "\n"}.get(kind)
                elem.clear()
                if piece:
                    parts.append(piece)
                    size += len(piece)
                if kind == "p" and (size >= budget * 2 or cancelled()):
                    trimmed = size >= budget * 2
                    break
    text, cut = _trim("".join(parts), budget)
    return Extract(text, trimmed or cut)


def _extract_pdf(path: Path, budget: int, cancelled: Callable[[], bool]) -> Extract:
    try:
        from pypdf import PdfReader
    except ImportError:
        raise Unreadable(DAMAGED) from None
    with open(path, "rb") as f:
        reader = PdfReader(f, strict=False)
        if reader.is_encrypted:
            try:
                unlocked = reader.decrypt("")
            except Exception:  # a wrong password, or the optional crypto library is missing
                unlocked = 0
            if not unlocked:
                raise Unreadable(PROTECTED)
        total = len(reader.pages)
        parts: list[str] = []
        size = read = 0
        for number in range(min(total, MAX_PDF_PAGES)):
            if cancelled() or size >= budget:
                break
            page_text = reader.pages[number].extract_text() or ""
            parts.append(page_text)
            size += len(page_text)
            read = number + 1
    text, cut = _trim("\n".join(parts), budget)
    if not text:
        raise Unreadable(SCANNED)
    return Extract(text, cut or read < total, read, total)


def extract_text(path: Path, budget: int, cancelled: Callable[[], bool] = lambda: False) -> Extract:
    """The text of a .txt, .md, .pdf or .docx, at most `budget` characters. Raises Unreadable."""
    suffix = path.suffix.lower()
    if suffix not in READABLE:
        raise Unreadable(NOT_READABLE_TYPE)
    if suffix == ".pdf":
        return _extract_pdf(path, budget, cancelled)
    if suffix == ".docx":
        return _extract_docx(path, budget, cancelled)
    return _extract_plain(path, budget, cancelled)

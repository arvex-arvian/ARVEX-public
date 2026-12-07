"""PDF export through headless Microsoft Edge, which comes with Windows. Windows only; it returns None elsewhere.

Edge opens only the local HTML file. This module makes no network call of its own.
"""

from __future__ import annotations

import logging
import subprocess
import tempfile
from pathlib import Path

from ..apps_launch import find_edge  # moved next to find_chrome (#1275); tests patch `pdf.find_edge`

log = logging.getLogger(__name__)

TIMEOUT = 30.0
MIN_BYTES = 1024
_warned = False


def _skip(reason: str) -> None:
    global _warned
    if not _warned:
        _warned = True
        log.info("PDF export skipped: %s", reason)


def export_pdf(html_path: Path, pdf_path: Path) -> Path | None:
    """Print `html_path` to `pdf_path`. None when Edge is missing, not Windows, it timed out or wrote no file."""
    edge = find_edge()
    if edge is None:
        _skip("Edge not found or not Windows")
        return None
    pdf_path.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(prefix="arvex-edge-", ignore_cleanup_errors=True) as profile:
        cmd = [
            str(edge), "--headless", "--disable-gpu", "--no-first-run", "--no-pdf-header-footer",
            f"--user-data-dir={profile}", f"--print-to-pdf={pdf_path}", html_path.resolve().as_uri(),
        ]
        try:
            subprocess.run(cmd, timeout=TIMEOUT, check=False, capture_output=True)
        except (OSError, subprocess.SubprocessError) as exc:
            _skip(type(exc).__name__)
            return None
    if pdf_path.is_file() and pdf_path.stat().st_size > MIN_BYTES:
        return pdf_path
    _skip("Edge wrote no PDF")
    return None

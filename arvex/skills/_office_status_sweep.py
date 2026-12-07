"""Office status: "how many needs-info tickets moved today?" (#2373), read from the needs-info sweep's log.

The hourly queue top-up's needs-info sweep (scripts/office_needs_info_sweep.py) writes
`data/office_needs_info_sweep.log` on this PC. This counts today's lines and answers in fixed words: numbers only, no
network and no Claude call. No log yet is "none moved"; a log that can't be read is said so, never counted as zero.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from ..watch.needs_info_log import LOG_FILE, live_line, moved_line

_SWEPT = re.compile(r"how many needs info(?: tickets)?(?: have| were| got)? (?:moved|cleared|gone back)(?: today)?"
                    r"|(?:did|has) the office (?:move|clear|cleared|moved) (?:any )?needs info(?: tickets)?(?: today)?")
# "how many tickets wait for a live check?": the built ones the sweep left alone today
_LIVE = re.compile(r"(?:how many|which) tickets (?:wait|are waiting|are left) (?:for|on) (?:a )?live checks?"
                   r"(?: today)?")


def read_swept_line(data_dir: Path, now: datetime, live: bool = False) -> str:
    """The spoken answer: today's moves, or with `live` the tickets waiting for a live check. Blocking file read: call
    it through `asyncio.to_thread`."""
    path = data_dir / LOG_FILE
    try:
        text = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
    except OSError:
        text = None
    return live_line(text, now) if live else moved_line(text, now)

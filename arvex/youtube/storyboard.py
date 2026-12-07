"""A Short's free storyboard and its OK gate (#1064): one shot per spoken line, a Veo prompt and a still for each.

Files only, standard library plus Pillow (through `titlecard.draw_card`): no network, no browser, no Claude call,
no Veo credits. The skill (`skills/shorts_storyboard.py`) asks Claude for the lines and prompts; this module checks,
saves and draws them.

- `storyboard.json` sits next to `script.md`: `{"version", "channel", "topic", "title", "shots": [{"n", "line",
  "speaker", "veo": {"subject", "camera", "motion", "seconds"}, "still"}]}`. One version only, never options.
- `storyboard/shot-NN.png` are 1080x1920 title-card stills with the shot's line, drawn locally.
- `storyboard_ok.json` is Dilshan's OK: `{"at", "fingerprint", "from"}`. It is not part of `review.json`, which is
  the upload approval. The fingerprint covers `storyboard.json` and `script.json`, so any change to either (by
  voice, phone or hand) makes the OK stale. A stale OK is kept, so ARVEX can say "changed since your OK".
- `storyboard_approved(folder)` is the gate the clip step must call before every clip.

The phone server and the voice commands run in one process, so `review.folder_lock` keeps their writes apart.

The shots live in `storyboard_shots.py` and the reads (state, gate, preview) in `storyboard_state.py` (#1768). Every
name there is imported back here, so `from arvex.youtube.storyboard import X` keeps working. The writes and the still
drawing stay here, so a test that patches `storyboard.draw_card` reaches `draw_still`.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import datetime, timezone

from . import shotlist  # noqa: F401
from .plan import ShortFolder
from .policy import RuleBreak, content_problems  # noqa: F401
from .review import folder_lock
from .storyboard_shots import (  # noqa: F401
    MAX_SHOTS,
    MAX_TEXT,
    SECONDS,
    STILLS,
    TITLE_MAX,
    VEO_FIELDS,
    VERSION,
    _text,
    build,
    lines_up,
    prompt_text,
    rule_breaks,
    seconds_of,
    shots_of,
    spoken_lines,
    still_name,
    veo_of,
    veo_problems,
    with_line,
)
from .storyboard_state import (  # noqa: F401
    _HEX,
    BOARD,
    FOLDER_RE,
    OK,
    SCRIPT,
    STILL_MAX,
    _ok_print,
    _read,
    _write_atomic,
    _write_atomic_text,
    fingerprint,
    latest,
    preview_of,
    read,
    state,
    still_file,
    storyboard_approved,
)
from .titlecard import draw_card

SOURCES = ("voice", "phone")


def save(folder: ShortFolder, board: dict) -> None:
    """Write `storyboard.json`. Raises OSError when it can't."""
    with folder_lock(folder.path):
        _write_atomic(folder.path / BOARD, board)


def make_stills(folder: ShortFolder, board: dict) -> None:
    """Draw every shot's still (`storyboard/shot-NN.png`). Raises OSError (or Pillow's error) when one fails."""
    (folder.path / STILLS).mkdir(exist_ok=True)
    for shot in shots_of(board):
        draw_still(folder, shot["n"], shot["line"])


def draw_still(folder: ShortFolder, n: int, line: str) -> None:
    out = folder.path / still_name(n)
    out.unlink(missing_ok=True)  # if the draw fails, the phone shows the line alone, not an old line's still
    tmp = out.with_name(out.name + ".tmp")
    draw_card(f"{n}. {line}", tmp)
    os.replace(tmp, out)


def approve(folder: ShortFolder, expected: str, source: str) -> bool:
    """Save the OK for the storyboard whose fingerprint is `expected` (the one Dilshan saw). False, and nothing
    saved, when there is no storyboard or it changed since. Raises OSError when the OK couldn't be written."""
    with folder_lock(folder.path):
        if read(folder) is None or fingerprint(folder) != expected:
            return False
        _write_atomic(folder.path / OK, {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                         "fingerprint": expected, "from": source if source in SOURCES else "voice"})
    return True


def replace_shot(folder: ShortFolder, n: int, line: str, veo: dict,
                 render: Callable[[dict], str] | None = None) -> bool:
    """Shot `n` gets a new spoken line and Veo prompt, in `storyboard.json` and the same line in `script.json`
    (and `script.md` as `render(script)` gives it). Returns True when this cleared an OK. Raises ValueError for a
    shot that doesn't exist or a board that no longer `lines_up` with its script, OSError when a file couldn't be
    written. The still is redrawn by the caller."""
    line, clean = _text(line), veo_of(veo)
    if not line or clean is None:
        raise ValueError("an empty line or prompt")
    with folder_lock(folder.path):
        board = read(folder)
        script = _read(folder.path / SCRIPT)
        if board is None or not isinstance(script, dict) or not lines_up(board, script):
            raise ValueError("no storyboard, or it no longer matches the script")
        shots = [{**s, "still": still_name(s["n"])} for s in shots_of(board)]  # all usable, so n is the position
        if not 1 <= n <= len(shots):
            raise ValueError("no such shot")
        was_approved = _ok_print(folder) == fingerprint(folder)
        script = with_line(script, n, line)
        shots[n - 1].update({"line": line, "veo": clean})
        board["shots"] = shots
        markdown = render(script) if render is not None else None  # before any write, in case it raises
        _write_atomic(folder.path / SCRIPT, script)  # first: a crash between the two still changes the fingerprint
        _write_atomic(folder.path / BOARD, board)
        if markdown is not None:
            _write_atomic_text(folder.path / "script.md", markdown)
    return was_approved

# Accent check report: the markdown and json files, the session file, and the spoken summary of either.
# Part of arvex/accent.py (#1728).

from __future__ import annotations

import datetime
import json
from pathlib import Path

from .accent_models import ModelRow, Result
from .accent_score import (
    FALLBACK_MODEL,
    MAX_SECONDS_PER_SENTENCE,
    REPORT_JSON,
    REPORT_MD,
    SESSION_JSON,
    WORST_LINES,
    score,
)
from .accent_suggest import Suggestions
from .voiceid import _write_atomic

# ---------------------------------------------------------------- report

def render_report(rows: list[ModelRow], recommended: str | None, suggestions: Suggestions,
                  date: datetime.date) -> str:
    out = [f"# Accent check, {date.isoformat()}", "",
           "| Model | Device | WER, no vocabulary | WER, with vocabulary | Seconds per sentence |",
           "| --- | --- | --- | --- | --- |"]
    for r in rows:
        if r.loaded:
            out.append(f"| {r.model} | {r.device} | {r.wer:.1f}% | {r.wer_prompt:.1f}% | {r.sec:.2f} |")
        else:
            out.append(f"| {r.model} | | {r.note} | | |")
    focus = _focus(rows, recommended)
    if focus:
        out += ["", f"## Worst lines ({focus.model}, with vocabulary)", ""]
        out += [f"- {errors} wrong: \"{result.expected}\" heard as \"{result.heard}\""
                for result, errors in _worst(focus)] or ["- None, every line was heard right."]
    out += ["", "## Suggestions", ""]
    out += [f"- fixups.txt: `{h} => {m}`" for h, m in suggestions.fixups] or ["- No fix-ups to suggest."]
    out += [f"- vocabulary.txt: `{w}`" for w in suggestions.vocabulary]
    if suggestions.mishears:
        out += ["", "## Mishears (not auto-fixed)", ""]
        out += [f"- heard \"{h}\" for \"{m}\" ({n}x)" for h, m, n in suggestions.mishears]
    out += ["", "## Recommendation", "", recommendation_text(recommended), ""]
    return "\n".join(out)


def recommendation_text(recommended: str | None) -> str:
    if recommended is None:
        return (f"None was fast enough ({MAX_SECONDS_PER_SENTENCE} s per sentence), keeping {FALLBACK_MODEL}.\n\n"
                f"    ARVEX_WHISPER_MODEL={FALLBACK_MODEL}")
    return f"Put this line in your .env file (ARVEX never edits it):\n\n    ARVEX_WHISPER_MODEL={recommended}"


def _focus(rows: list[ModelRow], recommended: str | None) -> ModelRow | None:
    loaded = [r for r in rows if r.loaded]
    return next((r for r in loaded if r.model == recommended), loaded[0] if loaded else None)


def _worst(row: ModelRow) -> list[tuple[Result, int]]:
    scored = [(r, score(r.expected, r.heard)[0]) for r in row.results]
    return sorted((s for s in scored if s[1] > 0), key=lambda s: -s[1])[:WORST_LINES]


def write_report(folder: Path, rows: list[ModelRow], recommended: str | None, suggestions: Suggestions,
                 today: datetime.date | None = None) -> Path:
    today = today or datetime.date.today()
    folder.mkdir(parents=True, exist_ok=True)
    device = next((r.device for r in rows if r.loaded), "")
    data = {"date": today.isoformat(), "device": device, "recommended": recommended,
            "rows": [{"model": r.model, "wer": round(r.wer, 1), "wer_prompt": round(r.wer_prompt, 1),
                      "sec": round(r.sec, 2)} for r in rows if r.loaded]}
    markdown = render_report(rows, recommended, suggestions, today)
    _write_atomic(folder / REPORT_JSON, lambda h: h.write(json.dumps(data, indent=2).encode("utf-8")))
    _write_atomic(folder / REPORT_MD, lambda h: h.write(markdown.encode("utf-8")))
    return folder / REPORT_MD


def write_session(folder: Path, model: str, words: int, errors: int, today: datetime.date | None = None) -> None:
    """What "learn my accent" heard, beside (never over) the command line's multi-model report.json."""
    data = {"date": (today or datetime.date.today()).isoformat(), "model": model, "words": words, "errors": errors}
    folder.mkdir(parents=True, exist_ok=True)
    _write_atomic(folder / SESSION_JSON, lambda h: h.write(json.dumps(data, indent=2).encode("utf-8")))


def _read_session(folder: Path) -> str:
    data = json.loads((folder / SESSION_JSON).read_text(encoding="utf-8"))
    words, errors = int(data["words"]), int(data["errors"])
    right = max(0, min(100, round(100 * (words - errors) / words))) if words > 0 else 0
    when = datetime.date.fromisoformat(data["date"])
    return f"Last session on {when.day} {when:%B}: {data['model']} got {right} words in 100 right."


def read_result(folder: Path | None, current_model: str = FALLBACK_MODEL) -> str:
    """One spoken sentence about the last check or session, whichever is newer.

    Reads the json files only, so editing report.md can't break it.
    """
    try:
        if folder is None:
            raise OSError("no data folder")
        session, report = folder / SESSION_JSON, folder / REPORT_JSON
        if session.is_file() and (not report.is_file() or session.stat().st_mtime >= report.stat().st_mtime):
            return _read_session(folder)
        data = json.loads((folder / REPORT_JSON).read_text(encoding="utf-8"))
        rows = [r for r in data["rows"] if isinstance(r, dict)]
        row = next((r for r in rows if r["model"] == current_model), None) or min(rows, key=lambda r: r["wer_prompt"])
        right = max(0, min(100, 100 - round(float(row["wer_prompt"]))))
        when = datetime.date.fromisoformat(data["date"])
        recommended = data.get("recommended")
        model = str(row["model"])
    except (OSError, ValueError, KeyError, TypeError):  # missing, unreadable, or not what we wrote
        return "I haven't run an accent check yet. Run python -m arvex.accent record, then check."
    advice = (f"None was fast enough, so I'd keep {FALLBACK_MODEL}." if recommended is None else
              f"I'd stay on {recommended}." if recommended == model else f"I'd switch to {recommended}.")
    return f"Last check on {when.day} {when:%B}: {model} got {right} words in 100 right. {advice}"

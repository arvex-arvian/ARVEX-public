"""Sinhala speech-to-text bench (#68): which free, local model hears Sinhala and mixed Sinhala-English best?

    python scripts/sinhala_stt_bench.py [folder]           # default %LOCALAPPDATA%\\ARVEX\\sinhala-bench
    python scripts/sinhala_stt_bench.py --device cpu       # the CPU-only fallback numbers
    python scripts/sinhala_stt_bench.py --ft D:\\models\\whisper-si-ct2   # add a Sinhala Whisper fine-tune
    python scripts/sinhala_stt_bench.py --download         # first run only: allow model downloads

The folder holds `name.wav` (16 kHz mono PCM16) with `name.txt` (what was said) next to each one. The
subfolder is the category in the table: pure, mixed, commands, slr52 (clips at the top level count as "clips").
Each model runs in a child process of its own, so a model that is missing, crashes or runs out of GPU memory
becomes an error row and the others still run. Peak VRAM/RAM are measured from here while the child runs.

Research only: nothing in `arvex/` changes. It runs offline (models load from this PC's cache only, unless
--download), reads clips from a folder outside the repo, writes nothing, and never prints what was heard.
MMS needs the optional packages in requirements-sinhala-bench.txt. See docs/design/sinhala-stt.md.
"""

from __future__ import annotations

import argparse
import contextlib
import multiprocessing
import os
import queue
import sys
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sinhala_stt_bench_clips import (  # noqa: E402, F401  (re-exported: clips and scoring moved there in #1772)
    TOP_LEVEL,
    Clip,
    _wav_format,
    default_folder,
    normalise_si,
    pair_clips,
    score,
)
from sinhala_stt_bench_models import (  # noqa: E402, F401  (re-exported: the models moved there in #1772)
    MMS_LANGUAGE,
    MMS_MODEL,
    Candidate,
    MmsCandidate,
    Spec,
    WhisperCandidate,
    _Meter,
    candidate_specs,
    make_candidate,
)
from sinhala_stt_bench_rows import (  # noqa: E402, F401  (re-exported: rows and results moved there in #1772)
    EN_CATEGORIES,
    MAX_ERROR,
    MAX_SECONDS,
    Bench,
    Row,
    _applies,
    _language_name,
    _measured,
    _percent,
    _read_audio,
    _row,
    _short,
    recommend,
    render,
    run_candidate,
)

from arvex.accent import arvex_is_running  # noqa: E402

CPU_MAX_SECONDS = 3.0  # the CPU-only fallback
TIMEOUT = 3600.0  # seconds one model may take for the whole folder, load included
SAMPLE_EVERY = 0.1  # seconds between RAM/VRAM samples


# ---------------------------------------------------------------- child process and measuring

def _child(spec: Spec, clips: list[Clip], results) -> None:
    """Runs in a spawned process: offline unless --download, then one model over every clip."""
    if not spec.download:
        os.environ["HF_HUB_OFFLINE"] = "1"
        os.environ["TRANSFORMERS_OFFLINE"] = "1"
    try:
        results.put(("rows", run_candidate(make_candidate(spec), clips)))
    except Exception as exc:  # reported as the model's error row by the parent
        results.put(("error", _short(exc)))


def run_isolated(spec: Spec, clips: list[Clip], timeout: float = TIMEOUT, target: Callable = _child,
                 meter: Callable[[], _Meter] = _Meter) -> list[Row]:
    """One model in its own spawned process. Never raises: a failure, crash or timeout is an error row."""
    ctx = multiprocessing.get_context("spawn")
    results = ctx.Queue()
    proc = ctx.Process(target=target, args=(spec, clips, results), daemon=True)
    m = meter()
    outcome = None
    try:
        proc.start()
        deadline = time.monotonic() + timeout
        while outcome is None:
            m.sample(proc.pid)
            try:
                outcome = results.get(timeout=SAMPLE_EVERY)
            except queue.Empty:
                if not proc.is_alive():
                    with contextlib.suppress(queue.Empty):  # it may have put its answer just before exiting
                        outcome = results.get(timeout=SAMPLE_EVERY)
                    if outcome is None:
                        outcome = ("error", f"crashed (exit code {proc.exitcode})")
                elif time.monotonic() > deadline:
                    outcome = ("error", f"timed out after {timeout:.0f} s")
    finally:
        if proc.is_alive():
            proc.join(5)
        if proc.is_alive():
            proc.terminate()
            proc.join(5)
        m.close()
    kind, value = outcome
    rows = value if kind == "rows" else [Row(spec.name, "-", "all", error=value)]
    for row in rows:
        row.peak_ram_mb = m.peak_ram // 2**20
        row.peak_vram_mb = None if m.peak_vram is None else m.peak_vram // 2**20
        row.recommendable = spec.recommendable
    return rows


def run_bench(specs: list[Spec], clips: list[Clip], say: Callable[[str], None] = print,
              run: Callable[[Spec, list[Clip]], list[Row]] = run_isolated, max_seconds: float = MAX_SECONDS) -> Bench:
    bench = Bench()
    for spec in specs:
        say(f"{spec.name}: running on {len(clips)} clips...")
        rows = run(spec, clips)
        for row in rows:
            if row.error:
                say(f"{spec.name}: {row.error} (carrying on with the rest)")
        bench.rows.extend(rows)
    bench.recommended = recommend(bench.rows, max_seconds)
    return bench


def _arvex_port() -> int | None:
    try:
        from arvex.config import Settings

        return Settings.from_env().port
    except Exception:  # a broken .env must not stop a dev bench
        return None


def main(argv: list[str] | None = None, say: Callable[[str], None] = print,
         running: Callable[[int], bool] = arvex_is_running,
         run: Callable[[Spec, list[Clip]], list[Row]] = run_isolated) -> int:
    parser = argparse.ArgumentParser(prog="python scripts/sinhala_stt_bench.py",
                                     description="Score free local speech-to-text models on Sinhala clips.")
    shown = str(default_folder()).replace("%", "%%")  # argparse formats help with %
    parser.add_argument("folder", nargs="?", type=Path, default=None, help=f"clips folder (default: {shown})")
    parser.add_argument("--device", choices=("cuda", "cpu"), default="cuda")
    parser.add_argument("--ft", type=Path, default=None, help="a Sinhala Whisper fine-tune, as a CTranslate2 folder")
    parser.add_argument("--download", action="store_true", help="allow downloading model weights (else offline)")
    args = parser.parse_args(argv)
    folder = args.folder or default_folder()
    if not folder.is_dir():
        say(f"No clips folder at {folder}. Make it and add .wav + .txt pairs (docs/design/sinhala-stt.md).")
        return 1
    clips, warnings = pair_clips(folder)
    for warning in warnings:
        say(f"warning: {warning}")
    if not clips:
        say(f"No usable clips in {folder}.")
        return 1
    if args.ft is not None and not args.ft.is_dir():
        say(f"--ft {args.ft} isn't a folder; convert the fine-tune to CTranslate2 first (see the doc).")
        return 1
    port = _arvex_port()
    if port is not None and running(port):
        say("warning: ARVEX is running. Its Whisper holds GPU memory and slows these numbers; close it first.")
    say(f"{len(clips)} clips, {sum(c.seconds for c in clips):.0f} s of audio, device {args.device}"
        f"{'' if args.download else ', offline'}.")
    max_seconds = MAX_SECONDS if args.device == "cuda" else CPU_MAX_SECONDS
    bench = run_bench(candidate_specs(args.device, args.ft, args.download), clips, say, run, max_seconds)
    say("\n" + render(bench.rows))
    best = bench.recommended
    if not _measured(bench.rows):  # nothing was timed, so this says nothing about speed
        say(f"\nNo allowed model ran on {args.device}, see the error rows. Nothing was measured.")
        return 1
    if best is None:
        say(f"\nNo allowed model met the bar ({max_seconds} s per clip) on {args.device}.")
    else:
        say(f"\nBest within the bar on {args.device}: {best.model} with language {best.language} "
            f"({best.wer:.1f}% WER, {best.sec_per_clip:.2f} s per clip).")
    return 0


if __name__ == "__main__":
    sys.exit(main())

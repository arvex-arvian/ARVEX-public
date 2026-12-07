"""Fine-tune Whisper on Dilshan's own reading set (#1065 step 2, #2136): check, plan, and the before/after report.

    python scripts/voice_finetune.py --check            # is this PC ready? samples, packages, base model, disk
    python scripts/voice_finetune.py --plan             # what a run would do, how long (ESTIMATE), where it saves
    python scripts/voice_finetune.py --before out.json  # quick look: what Whisper heard when the lines were recorded
    python scripts/voice_finetune.py --eval MODEL_DIR out.json   # word error rate and lag: the current model, the new
    python scripts/voice_finetune.py --report old.json new.json  # better and not slower, or keep the current model

Local only: no Claude, no network, nothing uploaded, nothing recorded here (the samples come from "record my reading
set", arvex/skills/voice_samples.py). A training run and any model download wait for Dilshan's OK, so there is no
train command yet. The held-out lines (every HOLD_EVERY-th) are never trained on; the lag (seconds of work per second
of speech) must not grow more than LAG_SLACK. Only two `--eval` files (same lines, same settings, both timed) can say
switch: `--before` has no lag and was heard live, so `--report` on it always keeps the current model.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "data" / "voice-samples"
BASE = ROOT / "models" / "whisper-hf"  # Hugging Face weights to train from (faster-whisper's CTranslate2 can't train)
OUT = ROOT / "data" / "voice-model"
MIN_SAMPLES = 50
HOLD_EVERY = 5  # every 5th line is held out for the before/after check
MIN_FREE_GB = 5.0
PACKAGES = ("torch", "transformers", "peft", "soundfile")  # requirements-train.txt comes with the train step
EPOCHS, LORA_RANK, LEARNING_RATE, BATCH = 3, 8, 1e-4, 4
SECONDS_PER_STEP_CPU = 6.0  # ESTIMATE for a small Whisper on a laptop CPU, one batch of 4 short lines
LAG_SLACK = 1.10


def load_samples(folder: Path = SAMPLES) -> list[dict]:
    """The manifest rows whose recording is still there, by line number."""
    rows = {}
    manifest = folder / "samples.jsonl"
    if manifest.is_file():
        for line in manifest.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and isinstance(row.get("n"), int) and (folder / f"{row['n']:03d}.wav").is_file():
                rows[row["n"]] = row  # a line read again replaces the older row
    return [rows[n] for n in sorted(rows)]


def split(rows: list[dict]) -> tuple[list[dict], list[dict]]:
    """(train, held out): fixed by line number, so before and after test the same lines."""
    held = [r for r in rows if r["n"] % HOLD_EVERY == 0]
    return [r for r in rows if r["n"] % HOLD_EVERY != 0], held


def word_error_rate(rows: list[dict], heard_key: str = "heard") -> float | None:
    from arvex.accent_score import score

    errors = words = 0
    for row in rows:
        e, w = score(row["text"], row.get(heard_key) or "")
        errors, words = errors + e, words + w
    return round(errors / words, 4) if words else None


def check(folder: Path = SAMPLES, base: Path = BASE, out: Path = OUT, find=importlib.util.find_spec,
          free_gb=None) -> list[tuple[bool, str]]:
    """(ok, line) for each thing a run needs. Nothing is imported, loaded or downloaded."""
    rows = load_samples(folder)
    _train, held = split(rows)
    lines = [(len(rows) >= MIN_SAMPLES, f"{len(rows)} recorded lines (at least {MIN_SAMPLES}; "
                                        f"{len(held)} held out for the check)")]
    for name in PACKAGES:
        found = find(name) is not None
        lines.append((found, f"package {name}" + ("" if found else " (not installed: comes with the train step)")))
    has_base = base.is_dir() and any(base.glob("*/config.json"))
    lines.append((has_base, f"base model in {base.relative_to(ROOT).as_posix() if base.is_relative_to(ROOT) else base}"
                  + ("" if has_base else " (a download, waits for Dilshan's OK)")))
    if free_gb is None:
        target = out if out.exists() else out.parent if out.parent.exists() else ROOT
        free_gb = shutil.disk_usage(target).free / 1e9
    lines.append((free_gb >= MIN_FREE_GB, f"{free_gb:.1f} GB free (at least {MIN_FREE_GB:.0f} GB)"))
    return lines


def plan(folder: Path = SAMPLES) -> list[str]:
    rows = load_samples(folder)
    train, held = split(rows)
    steps = EPOCHS * -(-len(train) // BATCH)
    minutes = steps * SECONDS_PER_STEP_CPU / 60
    return [
        f"Train on {len(train)} lines, keep {len(held)} back for the before/after check.",
        f"LoRA rank {LORA_RANK} on the attention q and v layers, {EPOCHS} passes, learning rate {LEARNING_RATE}, "
        f"batches of {BATCH}: {steps} steps, about {minutes:.0f} minutes on this CPU (ESTIMATE).",
        f"Base model: {BASE.relative_to(ROOT).as_posix()}. Offline only (HF_HUB_OFFLINE=1): nothing is downloaded.",
        f"Saves to {OUT.relative_to(ROOT).as_posix()}/<date>/, converted for faster-whisper; the current model stays.",
        "Then: --eval the current model and the new one, compare with --report, and switch only if the word error "
        f"rate drops and the lag grows by no more than {round((LAG_SLACK - 1) * 100)}%.",
        "Not started: a training run waits for Dilshan's OK.",
    ]


def before(folder: Path = SAMPLES) -> dict:
    """A quick look: what Whisper heard live when each held-out line was recorded. No lag, so never a switch."""
    _train, held = split(load_samples(folder))
    return {"model": "as recorded", "lines": len(held), "held": [r["n"] for r in held], "wer": word_error_rate(held),
            "lag": None}


def evaluate(rows: list[dict], transcribe, model: str, folder: Path = SAMPLES, clock=None) -> dict:
    """Run `transcribe(wav_path) -> text` over the held-out lines: the word error rate and the lag (seconds of work
    per second of speech). A clip that can't be read is skipped and listed under "failed"; the rest still count."""
    clock = clock or time.perf_counter
    _train, held = split(rows)
    heard, failed, spent = [], [], 0.0
    for row in held:
        started = clock()
        try:
            text = transcribe(folder / f"{row['n']:03d}.wav")
        except Exception as exc:  # a truncated clip from a cut-off recording, or one locked by antivirus
            failed.append(row["n"])
            print(f"Line {row['n']} skipped: {type(exc).__name__}", file=sys.stderr)
            continue
        spent += clock() - started
        heard.append({**row, "after": text})
    speech = sum(float(r.get("seconds") or 0) for r in heard)
    return {"model": model, "lines": len(heard), "held": [r["n"] for r in heard], "failed": failed,
            "wer": word_error_rate(heard, "after"), "lag": round(spent / speech, 3) if speech else None}


def whisper_at(model_dir: str):
    """faster-whisper on a model folder already on this PC; nothing is downloaded."""
    from faster_whisper import WhisperModel

    model = WhisperModel(model_dir, device="cpu", compute_type="int8", local_files_only=True)
    return lambda wav: " ".join(seg.text.strip() for seg in model.transcribe(str(wav), language="en")[0])


def verdict(old: dict, new: dict) -> tuple[bool, str]:
    """Whether to switch to the new model, and why, in plain words."""
    if old.get("wer") is None or new.get("wer") is None:
        return False, "No word error rate to compare: keep the current model."
    if old.get("held") is None or old.get("held") != new.get("held"):
        return False, "The two checks used different lines: run both on the same held-out set."
    words = f"Word error rate {old['wer']:.1%} before, {new['wer']:.1%} after"
    if old.get("lag") is None or new.get("lag") is None:
        return False, (f"{words}, but there is no lag to compare: run --eval on the current model folder too and "
                       "report the two --eval files. Keep the current model for now.")
    if new["lag"] > old["lag"] * LAG_SLACK:
        return False, f"{words}, but it is more than {round((LAG_SLACK - 1) * 100)}% slower. Keep the current model."
    if new["wer"] < old["wer"]:
        return True, f"{words}. Switch to the new model."
    return False, f"{words}. No better: keep the current model."


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--plan", action="store_true")
    parser.add_argument("--before", metavar="OUT")
    parser.add_argument("--eval", nargs=2, metavar=("MODEL_DIR", "OUT"))
    parser.add_argument("--report", nargs=2, metavar=("BEFORE", "AFTER"))
    args = parser.parse_args(argv)
    if args.check:
        results = check(SAMPLES, BASE, OUT)
        for ok, line in results:
            print(f"{'OK     ' if ok else 'MISSING'} {line}")
        return 0 if all(ok for ok, _ in results) else 1
    if args.plan:
        print("\n".join(plan(SAMPLES)))
        return 0
    if args.before:
        Path(args.before).write_text(json.dumps(before(SAMPLES), indent=1), encoding="utf-8")
        print(f"Wrote {args.before}")
        return 0
    if args.eval:
        result = evaluate(load_samples(SAMPLES), whisper_at(args.eval[0]), Path(args.eval[0]).name, SAMPLES)
        Path(args.eval[1]).write_text(json.dumps(result, indent=1), encoding="utf-8")
        skipped = f", {len(result['failed'])} unreadable lines skipped" if result["failed"] else ""
        print(f"Wrote {args.eval[1]}: word error rate {result['wer']}, lag {result['lag']}{skipped}")
        return 0
    if args.report:
        old, new = (json.loads(Path(p).read_text(encoding="utf-8")) for p in args.report)
        switch, why = verdict(old, new)
        print(why)
        return 0 if switch else 1
    parser.print_help()
    return 2


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    sys.exit(main(sys.argv[1:]))

"""Train the ARVEX persona model (#38, was GitHub #178): a small local model, fine-tuned on Dilshan's own chats.

    python scripts/train_persona.py --check                 # is the training set there and sound? (no packages)
    python scripts/train_persona.py --plan                  # what would run, and the time and disk it needs
    python scripts/train_persona.py --run                   # train (needs a GPU and requirements-train.lock)

Input: the training set from `python -m arvex.training_set` (#37) in `data/training/`. Base model: a small
instruct model with an open licence (default `Qwen/Qwen2.5-3B-Instruct`, the same family as the default local
brain). Method: LoRA (only small adapter weights are trained), 2 epochs, so it fits a consumer GPU. After training,
the adapter is merged and saved in `data/training/arvex-persona/`; `--plan` prints the commands that turn it
into an Ollama model named `arvex-persona` (llama.cpp's converter to an f16 GGUF, `llama-quantize` to Q4_K_M, then
`ollama create`).

Nothing leaves the PC: the chats are read from disk, the model trains here, and the result stays in `data/`.
Downloading the base model (about 6 GB) happens only with --run, after a y/N question. The trained model holds
Dilshan's own chats and can repeat them, so it is never pushed or uploaded anywhere. Whether the persona model is
better is for the evals and `scripts/local_model_bench.py` (#25) to show before ARVEX ever uses it.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from arvex.config import Settings  # noqa: E402
from arvex.persona_check import MIN_EXAMPLES, OUT_NAME, Check, check_set  # noqa: E402,F401 - re-exported for callers
from arvex.training_files import EVAL_FILE, TRAIN_FILE, training_dir  # noqa: E402

BASE_MODEL = "Qwen/Qwen2.5-3B-Instruct"
EPOCHS, LORA_RANK, LEARNING_RATE = 2, 16, 2e-4


def plan(folder: Path, base: str = BASE_MODEL) -> str:
    out = folder / OUT_NAME
    return "\n".join([
        f"Base model: {base} (open licence; about 6 GB to download once)",
        f"Method: LoRA rank {LORA_RANK}, {EPOCHS} epochs, learning rate {LEARNING_RATE}, on "
        f"{folder / TRAIN_FILE}, checked against {folder / EVAL_FILE}",
        "Needs: an NVIDIA GPU with 8 GB or more, pip install --require-hashes -r requirements-train.lock, "
        "about 15 GB free disk",
        f"Output: {out} (the merged model)",
        "Then, to use it in Ollama:",
        f"  python llama.cpp/convert_hf_to_gguf.py {out} --outfile {out}-f16.gguf --outtype f16",
        f"  llama-quantize {out}-f16.gguf {out}.gguf Q4_K_M",
        f"  ollama create {OUT_NAME} -f {folder / 'Modelfile'}",
        "The model holds your own chats: keep it on this PC (no ollama push, no upload, no copying it elsewhere).",
        f"Check it first: python scripts/local_model_bench.py qwen2.5:3b {OUT_NAME}",
    ])


def modelfile(gguf: Path) -> str:
    """The Ollama Modelfile for the trained model: the GGUF, and ARVEX's usual short-reply settings."""
    return f"FROM {gguf.as_posix()}\nPARAMETER temperature 0.6\nPARAMETER num_ctx 2048\n"


def run(folder: Path, base: str = BASE_MODEL) -> int:  # pragma: no cover  (needs a GPU and the training packages)
    try:
        from datasets import load_dataset
        from peft import LoraConfig
        from trl import SFTConfig, SFTTrainer
    except ImportError:
        print("The training packages aren't installed: pip install --require-hashes -r requirements-train.lock")
        return 1
    # The "json" builder reads the two local files only: nothing comes from the Hugging Face Hub, so no revision to pin.
    data = load_dataset("json", data_files={"train": str(folder / TRAIN_FILE),  # nosec B615
                                            "eval": str(folder / EVAL_FILE)})
    trainer = SFTTrainer(
        model=base, train_dataset=data["train"], eval_dataset=data["eval"],
        peft_config=LoraConfig(r=LORA_RANK, lora_alpha=2 * LORA_RANK, lora_dropout=0.05, task_type="CAUSAL_LM"),
        args=SFTConfig(output_dir=str(folder / f"{OUT_NAME}-lora"), num_train_epochs=EPOCHS,
                       learning_rate=LEARNING_RATE, per_device_train_batch_size=2, gradient_accumulation_steps=8,
                       eval_strategy="epoch", logging_steps=10, report_to=[], gradient_checkpointing=True,
                       model_init_kwargs={"torch_dtype": "bfloat16"}))  # fp32 would not fit an 8 GB GPU
    trainer.train()
    merged = trainer.model.merge_and_unload()
    merged.save_pretrained(folder / OUT_NAME)
    trainer.processing_class.save_pretrained(folder / OUT_NAME)
    (folder / "Modelfile").write_text(modelfile(folder / f"{OUT_NAME}.gguf"), encoding="utf-8")
    print("Trained. Next: the GGUF and ollama create steps from --plan.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train the ARVEX persona model (#38).")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--plan", action="store_true")
    mode.add_argument("--run", action="store_true")
    parser.add_argument("--data", type=Path, help="the training folder (default: data/training next to the database)")
    parser.add_argument("--base", default=BASE_MODEL)
    args = parser.parse_args(argv)
    folder = args.data or training_dir(Settings.from_env().db_path)  # where arvex.training_set writes it
    found = check_set(folder)
    print(f"Training set: {found.train} chats to train on, {found.evals} to check against.")
    for problem in found.problems:
        print(f"- {problem}")
    if args.check:
        return 0 if found.ok else 1
    if args.plan:
        print(plan(folder, args.base))
        return 0
    if not found.ok or not confirmed(f"Download {args.base} (about 6 GB) and train on this PC? [y/N] "):
        return 1
    return run(folder, args.base)


def confirmed(question: str) -> bool:
    try:
        return input(question).strip().lower() in ("y", "yes")
    except EOFError:  # nobody at the keyboard: don't start
        return False


if __name__ == "__main__":
    sys.exit(main())

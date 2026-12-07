"""Training the ARVEX persona model (#38): the checks, plan and Modelfile. No training runs here, nothing downloads."""

import json

from arvex.training_files import EVAL_FILE, OUT_DIR, TRAIN_FILE, write
from arvex.training_set import build
from scripts import train_persona
from scripts.train_persona import MIN_EXAMPLES, OUT_NAME, check_set, main, modelfile, plan

ROW = ("give me a fact about tea number {n}", "Fact {n}: Ceylon tea grows in the hills.", "[]")


def make_set(folder, count):
    rows = [tuple(part.format(n=n) for part in ROW) for n in range(count)]
    train, evals, _ = build(rows, "Dilshan")
    write(folder, train, evals)
    return len(train), len(evals)


def test_a_missing_set_says_how_to_make_it(tmp_path):
    found = check_set(tmp_path)
    assert not found.ok and any("python -m arvex.training_set" in p for p in found.problems)


def test_a_small_set_is_not_enough(tmp_path):
    make_set(tmp_path, 30)
    found = check_set(tmp_path)
    assert not found.ok and any(f"at least {MIN_EXAMPLES}" in p for p in found.problems)


def test_an_empty_set_is_not_enough(tmp_path):
    write(tmp_path, [], [])  # what python -m arvex.training_set writes when the daily log is off or empty
    found = check_set(tmp_path)
    assert not found.ok and found.train == 0 and any(f"at least {MIN_EXAMPLES}" in p for p in found.problems)
    assert main(["--check", "--data", str(tmp_path)]) == 1


def test_a_good_set_passes(tmp_path):
    train, evals = make_set(tmp_path, 300)
    found = check_set(tmp_path)
    assert found.ok and (found.train, found.evals) == (train, evals) and train >= MIN_EXAMPLES


def test_a_broken_record_is_caught(tmp_path):
    make_set(tmp_path, 300)
    with open(tmp_path / TRAIN_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps({"messages": [{"role": "user", "content": "hi"}]}) + "\n")
    assert any("has roles ['user']" in p for p in check_set(tmp_path).problems)
    (tmp_path / EVAL_FILE).write_text("not json\n", encoding="utf-8")
    assert any("is not a chat record" in p for p in check_set(tmp_path).problems)


def test_the_plan_and_the_modelfile(tmp_path):
    text = plan(tmp_path)
    assert "LoRA" in text and f"ollama create {OUT_NAME}" in text and "local_model_bench.py" in text
    assert modelfile(tmp_path / "x.gguf").startswith(f"FROM {(tmp_path / 'x.gguf').as_posix()}\n")
    assert "no ollama push" in text


def test_the_plan_makes_the_gguf_the_modelfile_points_at(tmp_path):
    text, out = plan(tmp_path), tmp_path / OUT_NAME
    # convert_hf_to_gguf.py only takes f32/f16/bf16/q8_0/tq1_0/tq2_0/auto; Q4_K_M is llama-quantize's job
    assert f"--outfile {out}-f16.gguf --outtype f16\n" in text and "q4_k_m" not in text
    # run() writes the Modelfile with FROM <folder>/<OUT_NAME>.gguf, so that is what llama-quantize must write
    assert f"llama-quantize {out}-f16.gguf {tmp_path / f'{OUT_NAME}.gguf'} Q4_K_M\n" in text


def test_the_default_folder_is_next_to_the_database(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ARVEX_DB_PATH", str(tmp_path / "elsewhere" / "arvex.db"))
    make_set(tmp_path / "elsewhere" / OUT_DIR, 300)
    assert main(["--check"]) == 0
    assert "chats to train on" in capsys.readouterr().out


def test_run_asks_before_downloading(tmp_path, monkeypatch):
    make_set(tmp_path, 300)
    started = []
    monkeypatch.setattr(train_persona, "run", lambda folder, base: started.append(folder) or 0)
    monkeypatch.setattr("builtins.input", lambda question: "n")
    assert main(["--run", "--data", str(tmp_path)]) == 1 and not started

    def no_keyboard(question):
        raise EOFError

    monkeypatch.setattr("builtins.input", no_keyboard)
    assert main(["--run", "--data", str(tmp_path)]) == 1 and not started
    monkeypatch.setattr("builtins.input", lambda question: "y")
    assert main(["--run", "--data", str(tmp_path)]) == 0 and started == [tmp_path]


def test_the_command_checks_and_plans_without_training(tmp_path, capsys):
    assert main(["--check", "--data", str(tmp_path)]) == 1
    make_set(tmp_path, 300)
    assert main(["--check", "--data", str(tmp_path)]) == 0
    assert main(["--plan", "--data", str(tmp_path)]) == 0
    assert "Base model:" in capsys.readouterr().out

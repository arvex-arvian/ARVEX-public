"""The voice fine-tune script (#2136): check, plan, before numbers, evaluate and the switch verdict. Fake samples and
a fake transcriber: nothing is recorded, trained, loaded or downloaded."""

import json

from scripts import voice_finetune as vf


def samples(tmp_path, count, heard=lambda n, text: text):
    folder = tmp_path / "voice-samples"
    folder.mkdir()
    rows = []
    for n in range(1, count + 1):
        text = f"turn on the desk lights number {n}"
        (folder / f"{n:03d}.wav").write_bytes(b"RIFF")
        rows.append({"n": n, "text": text, "heard": heard(n, text), "seconds": 2.0})
    (folder / "samples.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n", encoding="utf-8")
    return folder


def test_samples_need_their_recording_and_a_reread_replaces_the_row(tmp_path):
    folder = samples(tmp_path, 3)
    (folder / "002.wav").unlink()
    with open(folder / "samples.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"n": 3, "text": "again", "heard": "again", "seconds": 1.0}) + "\n")
    rows = vf.load_samples(folder)
    assert [r["n"] for r in rows] == [1, 3] and rows[1]["text"] == "again"
    assert vf.load_samples(tmp_path / "none") == []


def test_every_fifth_line_is_held_out_and_never_trained_on(tmp_path):
    train, held = vf.split(vf.load_samples(samples(tmp_path, 12)))
    assert [r["n"] for r in held] == [5, 10] and not {r["n"] for r in train} & {5, 10}


def test_check_lists_what_is_missing_without_importing(tmp_path):
    folder = samples(tmp_path, 60)
    base = tmp_path / "whisper-hf"
    (base / "small").mkdir(parents=True)
    (base / "small" / "config.json").write_text("{}", encoding="utf-8")
    looked = []

    def find(name):
        looked.append(name)
        return None if name == "peft" else object()

    results = vf.check(folder, base, tmp_path / "out", find=find, free_gb=20.0)
    assert [ok for ok, _ in results] == [True, True, True, False, True, True, True]
    assert "peft (not installed" in results[3][1] and "requirements-train.txt" not in results[3][1]
    assert sorted(looked) == sorted(vf.PACKAGES)  # each package looked up once
    (tmp_path / "b").mkdir()
    short = vf.check(samples(tmp_path / "b", 10), tmp_path / "no", tmp_path / "out", find=lambda n: object(),
                     free_gb=1.0)
    assert [ok for ok, _ in short] == [False, True, True, True, True, False, False]
    assert "waits for Dilshan's OK" in short[5][1]


def test_the_plan_names_the_split_steps_and_that_nothing_started(tmp_path, monkeypatch):
    monkeypatch.setattr(vf, "SAMPLES", samples(tmp_path, 100))
    lines = vf.plan(vf.SAMPLES)
    assert lines[0] == "Train on 80 lines, keep 20 back for the before/after check."
    assert "60 steps" in lines[1] and "ESTIMATE" in lines[1]
    assert "nothing is downloaded" in lines[2] and lines[-1].startswith("Not started")


def test_before_uses_what_whisper_heard_when_recorded(tmp_path):
    folder = samples(tmp_path, 10, heard=lambda n, text: text.replace("desk", "disk") if n == 5 else text)
    result = vf.before(folder)
    assert result["lines"] == 2 and result["held"] == [5, 10]
    assert result["wer"] == round(1 / 14, 4) and result["lag"] is None


def test_evaluate_measures_wer_and_lag_on_the_held_out_lines(tmp_path):
    folder = samples(tmp_path, 10)
    texts = {r["n"]: r["text"] for r in vf.load_samples(folder)}
    ticks = iter([0.0, 1.0, 10.0, 12.0])
    seen = []

    def transcribe(wav):
        seen.append(wav.name)
        return texts[int(wav.stem)]

    result = vf.evaluate(vf.load_samples(folder), transcribe, "mine", folder, clock=lambda: next(ticks))
    assert seen == ["005.wav", "010.wav"]
    assert result == {"model": "mine", "lines": 2, "held": [5, 10], "failed": [], "wer": 0.0,
                      "lag": 0.75}  # 3 s of work for 4 s of speech


def test_an_unreadable_clip_is_skipped_and_listed_not_a_crash(tmp_path, capsys):
    folder = samples(tmp_path, 15)
    texts = {r["n"]: r["text"] for r in vf.load_samples(folder)}
    ticks = iter([0.0, 5.0, 6.0, 10.0, 11.0])  # line 5 starts and fails, 10 and 15 take a second each

    def transcribe(wav):
        if wav.stem == "005":
            raise EOFError("truncated")
        return texts[int(wav.stem)]

    result = vf.evaluate(vf.load_samples(folder), transcribe, "mine", folder, clock=lambda: next(ticks))
    assert result["held"] == [10, 15] and result["failed"] == [5] and result["lines"] == 2
    assert result["wer"] == 0.0 and result["lag"] == 0.5  # the failed line's time and speech don't count
    assert "Line 5 skipped: EOFError" in capsys.readouterr().err


def test_the_verdict():
    old = {"held": [5, 10], "wer": 0.12, "lag": 0.5}
    assert vf.verdict(old, {"held": [5, 10], "wer": 0.08, "lag": 0.52})[0] is True
    switch, why = vf.verdict(old, {"held": [5, 10], "wer": 0.08, "lag": 0.6})
    assert not switch and "slower" in why
    assert not vf.verdict(old, {"held": [5, 10], "wer": 0.12, "lag": 0.5})[0]
    assert not vf.verdict(old, {"held": [5], "wer": 0.01, "lag": 0.5})[0]
    assert not vf.verdict(old, {"held": [5, 15], "wer": 0.01, "lag": 0.5})[0]  # same count, other lines
    assert not vf.verdict({"wer": 0.2, "lag": 0.5}, {"wer": 0.1, "lag": 0.5})[0]  # no line list: can't tell
    assert not vf.verdict({"held": [5], "wer": None}, {"held": [5], "wer": 0.1})[0]


def test_no_switch_without_both_lags():
    """The reviewers' case (#2161): --before has no lag, the new model hears better but is 3x slower."""
    before = {"held": [5, 10], "wer": 0.2, "lag": None}
    switch, why = vf.verdict(before, {"held": [5, 10], "wer": 0.1, "lag": 1.5})
    assert not switch and "no lag to compare" in why and "--eval on the current model" in why
    assert not vf.verdict({"held": [5, 10], "wer": 0.2, "lag": 0.5}, {"held": [5, 10], "wer": 0.1, "lag": None})[0]


def test_the_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(vf, "SAMPLES", samples(tmp_path, 10))
    out = tmp_path / "before.json"
    assert vf.main(["--before", str(out)]) == 0 and json.loads(out.read_text(encoding="utf-8"))["lines"] == 2
    after = tmp_path / "after.json"
    after.write_text(json.dumps({"held": [5, 10], "wer": -1, "lag": 3.0}), encoding="utf-8")
    capsys.readouterr()
    assert vf.main(["--report", str(out), str(after)]) == 1 and "no lag to compare" in capsys.readouterr().out
    current = tmp_path / "current.json"
    current.write_text(json.dumps({"held": [5, 10], "wer": 0.2, "lag": 2.8}), encoding="utf-8")
    assert vf.main(["--report", str(current), str(after)]) == 0 and "Switch" in capsys.readouterr().out
    assert vf.main(["--plan"]) == 0
    assert vf.main([]) == 2

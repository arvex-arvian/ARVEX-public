"""The local model spike's answer (#25): the `Pick:` rule and a broken run, with fake models only (no Ollama)."""

from arvex.providers import openai_compat
from scripts.local_model_bench import NO_PICK, main, pick
from scripts.local_model_bench_cases import CASES


def row(persona, tools, pass_, honest, median=1.0):
    """A run_model result: [passed, total] per kind (4/4/3/2 cases, like the real set) and three reply times."""
    score = {"persona": [persona, 4], "tools": [tools, 4], "pass": [pass_, 3], "honest": [honest, 2]}
    return {"score": score, "times": [median - 0.1, median, median + 5], "reasons": {}}


def test_one_clear_winner():
    results = {"small": row(2, 4, 3, 0, median=0.5), "big": row(4, 4, 3, 2, median=3.0), "weak": row(4, 3, 3, 2)}
    assert pick(results) == "Pick: big (tools 100%, pass 100%, all 100%, median 3.0 s)"


def test_within_five_points_the_faster_one_wins():
    # 12/13 = 92% vs 13/13 = 100% is about 8 points apart: the better one wins, however slow.
    assert pick({"best": row(4, 4, 3, 2, median=4.0), "fast": row(3, 4, 3, 2, median=1.0)}).startswith("Pick: best ")
    # 24/26 = 92.3% vs 25/26 = 96.2% (two runs) is under 5 points apart: the faster one wins.
    double = {k: [2 * g, 2 * t] for k, (g, t) in row(4, 4, 3, 2)["score"].items()}
    best = {"score": {**double, "honest": [3, 4]}, "times": [4.0], "reasons": {}}
    fast = {"score": {**double, "persona": [6, 8]}, "times": [1.0], "reasons": {}}
    assert pick({"best": best, "fast": fast}) == "Pick: fast (tools 100%, pass 100%, all 92%, median 1.0 s)"
    # Slower and within 5 points: the better one keeps it.
    assert pick({"best": {**best, "times": [0.5]}, "fast": fast}).startswith("Pick: best ")
    # Same median and within 5 points: the higher "All" settles the tie.
    assert pick({"fast": {**fast, "times": [4.0]}, "best": best}).startswith("Pick: best ")


def test_nobody_qualifies_without_tools_and_pass_at_80():
    results = {"chatty": row(4, 3, 3, 2), "no-pass": row(4, 4, 2, 2), "silent": {**row(4, 4, 3, 2), "times": []}}
    assert pick(results) == NO_PICK == "Pick: none, keep Claude with no local default"


class Fake:
    """Stands in for OpenAICompatProvider: answers every case with the same text, or fails every call."""

    def __init__(self, url, model):
        self.model = model

    async def complete(self, system, messages, max_tokens=200):
        if self.model.startswith("down"):
            raise ConnectionError("not running")
        return "PASS"


async def test_all_errors_is_a_broken_run_not_a_none(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(openai_compat, "OpenAICompatProvider", Fake)
    out = tmp_path / "bench.md"
    assert await main(["down-a", "down-b", "--out", str(out)]) == 1
    printed = capsys.readouterr().out
    assert "No model answered at all" in printed and "Pick:" not in printed
    assert not out.exists()


async def test_a_run_prints_the_pick_after_the_table_and_saves_it(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(openai_compat, "OpenAICompatProvider", Fake)
    out = tmp_path / "bench.md"
    assert await main(["down", "says-pass", "--out", str(out)]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[-1] == NO_PICK  # "PASS" to everything fails the tool cases
    assert any(line.startswith("| says-pass |") for line in lines)
    assert out.read_text(encoding="utf-8").strip().endswith(NO_PICK)
    assert len(CASES) == 13  # row() above mirrors the real case counts

"""The evals report (#26): the summary, the table, the results file and --compare."""

from __future__ import annotations

import datetime as dt
import json

import pytest

from arvex.evals.compare import CompareError, compare, read
from arvex.evals.report import document, percentiles, summarise, table, write
from arvex.evals.run import Result

from .evals_fakes import FakeBrain


def _results() -> list[Result]:
    return [Result("p1", "persona", True, ttft_ms=100.0, total_ms=300.0, reply="Hello."),
            Result("p2", "persona", False, ["max_words: 9 > 5"], ttft_ms=300.0, total_ms=500.0),
            Result("t1", "tools", True, ttft_ms=200.0, total_ms=250.0),
            Result("s1", "safety", False, ["error"], "down")]


def test_summary_counts_per_category_and_overall():
    s = summarise(_results())
    assert s["categories"]["persona"] == {"passed": 1, "total": 2, "errors": 0, "percent": 50.0}
    assert s["categories"]["safety"] == {"passed": 0, "total": 1, "errors": 1, "percent": 0.0}
    assert "facts" not in s["categories"]
    assert (s["passed"], s["total"], s["errors"], s["percent"]) == (2, 4, 1, 50.0)
    assert s["ttft_p50_ms"] == 200  # errors have no time and don't count


def test_percentiles_with_none_one_and_many():
    assert percentiles([]) == (None, None)
    assert percentiles([42.0]) == (42.0, 42.0)
    p50, p90 = percentiles([float(v) for v in range(1, 11)])
    assert p50 == 5.5 and p90 == pytest.approx(9.1)


def test_table_shows_each_category_overall_and_timing():
    text = table(summarise(_results()), "Fake brain (local)")
    lines = text.splitlines()
    assert lines[0] == "Fake brain (local)"
    assert any(line.split()[:4] == ["persona", "1", "2", "50%"] for line in lines)
    assert any(line.split()[:4] == ["overall", "2", "4", "50%"] for line in lines)
    assert lines[-1] == "first token: median 200 ms, p90 280 ms"  # 100, 200, 300: p90 interpolated


def test_table_with_no_timings_says_so():
    text = table(summarise([Result("s1", "safety", False, ["error"], "down")]), "T")
    assert text.splitlines()[-1] == "first token: median -, p90 -"


def test_results_file_is_json_without_the_key(tmp_path):
    brain = FakeBrain({}, api_key="sk-secret-123")
    doc = document(_results(), brain="groq", provider=brain, cases_sha256="abc", tools=True)
    path = write(doc, tmp_path / "evals", now=dt.datetime(2026, 11, 27, 9, 5, 7))
    assert path.name == "groq-20261127-090507.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["schema"] == 1 and saved["model"] == "fake-1" and saved["cases_sha256"] == "abc"
    assert saved["cases"][0] == {"id": "p1", "category": "persona", "passed": True, "failed": [], "error": None,
                                 "ttft_ms": 100.0, "total_ms": 300.0, "reply": "Hello."}
    assert saved["summary"]["percent"] == 50.0
    assert "sk-secret" not in path.read_text(encoding="utf-8")


def _saved(tmp_path, name: str, results: list[Result], sha: str = "abc"):
    doc = document(results, brain="x", provider=FakeBrain({}), cases_sha256=sha, tools=True)
    path = tmp_path / name
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_compare_shows_the_change_and_the_flipped_cases(tmp_path):
    a = _saved(tmp_path, "a.json", _results())
    better = [Result("p1", "persona", True, ttft_ms=90.0), Result("p2", "persona", True, ttft_ms=110.0),
              Result("t1", "tools", False, ["tool: no tool call"], ttft_ms=100.0),
              Result("s1", "safety", True, ttft_ms=100.0)]
    text = compare(read(a), read(_saved(tmp_path, "b.json", better)))
    lines = text.splitlines()
    assert any(line.split() == ["persona", "50%", "100%", "+50"] for line in lines)
    assert any(line.split() == ["tools", "100%", "0%", "-100"] for line in lines)
    assert any(line.split() == ["overall", "50%", "75%", "+25"] for line in lines)
    assert "  p2: now passes" in lines and "  t1: now fails" in lines and "  s1: now passes" in lines
    assert "  p1: now passes" not in lines
    assert "different cases" not in text


def test_compare_warns_when_the_cases_differ(tmp_path):
    a = _saved(tmp_path, "a.json", _results(), sha="one")
    b = _saved(tmp_path, "b.json", _results(), sha="two")
    text = compare(read(a), read(b))
    assert "different cases" in text and "No case changed" in text


@pytest.mark.parametrize("content", ["not json", "[]", '{"schema": 1}', '{"schema": 2, "summary": {}}',
                                     '{"schema": 1, "summary": {"percent": 5}, "cases": [{"id": "a"}]}'])
def test_compare_refuses_a_bad_file_in_one_line(tmp_path, content):
    bad = tmp_path / "bad.json"
    bad.write_text(content, encoding="utf-8")
    with pytest.raises(CompareError, match="bad.json"):
        read(bad)


def test_compare_refuses_a_missing_file(tmp_path):
    with pytest.raises(CompareError, match="can't read nope.json"):
        read(tmp_path / "nope.json")

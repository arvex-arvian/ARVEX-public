"""#2131: an over-long rules file keeps whole rules, and the log says how much was left out. No API or audio."""

import logging

from arvex import owner_rules

RULES = ["- Rule one, said in a sentence\n  that goes on to a second line.", "- Rule two.",
         "- Rule three is long " + "x" * 80]


def _read(tmp_path, text: str, caplog, cap: int, header: bool = False) -> str:
    path = tmp_path / "rules.md"
    path.write_text(text, encoding="utf-8")
    with caplog.at_level(logging.WARNING, logger="arvex.owner_rules"):
        return owner_rules._read(path, header=header, cap=cap)


def test_an_over_long_file_keeps_whole_rules_and_says_how_many_were_left_out(tmp_path, caplog):
    assert owner_rules._fit("\n".join(RULES), 75) == ("\n".join(RULES[:2]), 1, 0)
    assert _read(tmp_path, "Intro\n---\n" + "\n".join(RULES), caplog, cap=75, header=True) == "\n".join(RULES[:2])
    assert "1 rule(s) and 0 other line(s) at its end were left out" in caplog.text


def test_a_prose_file_over_its_cap_keeps_whole_lines_not_nothing(tmp_path, caplog):
    lines = [f"Private rule {n} is written as a plain sentence." for n in range(10)]
    kept = _read(tmp_path, "\n".join(lines), caplog, cap=120)
    assert kept == "\n".join(lines[:2])
    assert "0 rule(s) and 8 other line(s) at its end were left out" in caplog.text


def test_a_first_rule_over_the_cap_is_cut_mid_rule_and_says_so(tmp_path, caplog):
    text = "One long paragraph of private rules " * 20 + "\n- A rule after it."
    kept = _read(tmp_path, text, caplog, cap=100)
    assert kept == text[:100]  # what fits, as before #2131, never nothing
    assert "first rule or line alone is longer than that, so it was cut mid-rule" in caplog.text
    assert "left out" not in caplog.text


def test_a_short_intro_before_one_huge_rule_is_kept_not_popped_as_a_heading(tmp_path, caplog):
    text = "Private rules\n- Never do this " + "x" * 200
    kept = _read(tmp_path, text, caplog, cap=100)
    assert kept == "Private rules"
    assert "0 rule(s)" not in caplog.text and "1 rule(s) and 0 other line(s)" in caplog.text


def test_a_heading_is_never_kept_without_a_rule_under_it(tmp_path, caplog):
    text = "Time\n- Say times in Melbourne time.\n\nMoney\n- Never spend money " + "x" * 80
    kept = _read(tmp_path, text, caplog, cap=60)
    assert kept == "Time\n- Say times in Melbourne time."
    assert "1 rule(s) and 1 other line(s) at its end were left out" in caplog.text

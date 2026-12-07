import pathlib
import subprocess

import pytest

from scripts import closes_check
from scripts.closes_check import LINE, fix_closing

OPEN = "Goal\n- [x] a\n- [ ] b\n"
DONE = "Goal\n- [x] a\n- [X] b\n"


def test_ticket_with_open_items_gets_part_of():
    new, reason = fix_closing("Did it.\n\nCloses #5\n", {5: OPEN})
    assert "Part of #5" in new and "Closes" not in new.replace(LINE, "")
    assert "#5 has 1 open item" in reason
    assert f"{LINE}{reason}" in new


def test_fully_ticked_ticket_keeps_closes():
    body = "Did it.\n\nCloses #5\n"
    assert fix_closing(body, {5: DONE}) == (body, "")


def test_no_closing_keyword_is_untouched():
    body = "Part of #5\nSee #6\n- [ ] later\n"
    assert fix_closing(body, {5: OPEN}) == (body, "")


def test_each_ticket_is_judged_on_its_own():
    new, _ = fix_closing("Closes #5\nFixes #6\n", {5: OPEN, 6: DONE})
    assert "Part of #5" in new and "Fixes #6" in new


def test_fixes_and_resolves_and_colon_change_too():
    new, _ = fix_closing("Fixes #5\nresolved: #6\n", {5: OPEN, 6: OPEN})
    assert "Part of #5" in new and "Part of #6" in new


def test_already_part_of_is_a_noop():
    body = "Part of #5\n"
    assert fix_closing(body, {5: OPEN}) == (body, "")


def test_second_run_changes_nothing():
    once, _ = fix_closing("Closes #5\n", {5: OPEN})
    assert fix_closing(once, {5: OPEN}) == (once, "")


def test_unticked_item_in_pr_body_counts():
    new, reason = fix_closing("Closes #5\n- [ ] Dilshan tries it on the PC\n", {5: DONE})
    assert "Part of #5" in new and "for Dilshan" in reason


def test_manual_check_line_counts():
    new, reason = fix_closing("Closes #5\n", {5: "Manual check: Dilshan says hello\n"})
    assert "Part of #5" in new and "manual check" in reason


def test_part_and_followup_named_in_reason():
    _, reason = fix_closing("Closes #5\n", {5: "- [ ] part B: the face\n- [ ] follow-up docs\n"})
    assert "part b" in reason and "follow-up" in reason


def test_code_block_is_ignored():
    body = "Closes #5\n```\nCloses #6\n- [ ] x\n```\n"
    assert fix_closing(body, {5: DONE, 6: OPEN}) == (body, "")


def test_unknown_ticket_and_odd_bodies_do_not_crash():
    assert fix_closing("", {}) == ("", "")
    assert fix_closing("Closes #9", {}) == ("Closes #9", "")
    assert fix_closing("Closes #99999999999999999999\r\n", {})[1] == ""


def test_run_edits_body_through_gh(monkeypatch):
    calls = []

    def fake(*args):
        calls.append(args)
        if args[:2] == ("pr", "view"):
            return "Closes #5\n"
        if args[:2] == ("issue", "view"):
            return OPEN
        return ""

    monkeypatch.setattr(closes_check, "_gh", fake)
    assert closes_check.run("12")
    assert calls[-1][:3] == ("pr", "edit", "12")


def test_run_rejects_non_numeric_pr(monkeypatch):
    monkeypatch.setattr(closes_check, "_gh", lambda *a: pytest.fail("gh must not run"))
    with pytest.raises(ValueError):
        closes_check.run("12; rm")


def test_api_error_never_blocks(monkeypatch, capsys):
    def boom(*args):
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(closes_check, "_gh", boom)
    assert closes_check.main(["12"]) == 0
    assert "skipped" in capsys.readouterr().out
    assert closes_check.main([]) == 0


# --- #1947 part 1: the builders are told the rule, and the office's own fallback PR body never closes ---------------
BUILDERS = ("backend-developer", "frontend-developer", "automation-engineer", "bug-fix-engineer", "ai-engineer",
            "devops-engineer", "integrations-engineer", "ios-developer", "ml-engineer", "performance-engineer",
            "reliability-engineer", "voice-engineer")


def test_every_builder_role_has_the_closes_rule():
    root = pathlib.Path(__file__).resolve().parents[1]
    for role in BUILDERS:
        text = (root / ".claude" / "agents" / f"{role}.md").read_text(encoding="utf-8")
        assert "`Closes #N` only when the whole ticket is done" in text and "`Part of #N`" in text, role
        assert "When unsure, use `Part of`" in text, role


def test_the_office_fallback_pr_body_says_part_of():
    root = pathlib.Path(__file__).resolve().parents[1]
    workflow = (root / ".github" / "workflows" / "office.yml").read_text(encoding="utf-8")
    fallback = [line for line in workflow.splitlines() if "the office did" in line and "pr-body.md" in line]
    assert len(fallback) == 1 and "Part of #%s" in fallback[0] and "Closes" not in fallback[0]

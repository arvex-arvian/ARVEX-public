"""#2303: Dilshan pays only for Claude and Gemini. The money guard fails a branch that adds something paid
without an approval row, and every role file carries the rule. Git on temp repos only, no network."""

import pathlib
import subprocess

import pytest

from scripts import money_guard as mg

ROOT = pathlib.Path(__file__).resolve().parents[1]
AGENTS = ROOT / ".claude" / "agents"
RULE = "**No money (#2303).**"
WORDS = mg.load_words()


def diff(path: str, *lines: str) -> str:
    body = "".join(f"+{line}\n" for line in lines)
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1,0 +2,{len(lines)} @@\n{body}"


def flagged(*diffs: str) -> list[str]:
    return mg.findings(mg.added_lines("".join(diffs)), WORDS)


APPROVAL = diff(mg.APPROVALS, "| Stripe checkout for the shop | AUD 0.30 a sale | 1 Dec 2026, 7:09pm | #2400 |")


def test_a_paid_sdk_added_fails_and_names_file_and_line():
    assert flagged(diff("requirements.txt", "stripe>=7")) == ["requirements.txt:2: 'stripe'"]
    assert flagged(diff("pyproject.toml", "x = 1", '"openai>=1.0",')) == ["pyproject.toml:3: 'openai'"]
    assert flagged(diff("arvex/tts.py", "key = os.environ['ELEVENLABS_API_KEY']")) == ["arvex/tts.py:2: 'elevenlabs'"]


def test_a_billing_step_in_a_doc_fails():
    found = flagged(diff("docs/SETUP.md", "3. Open the billing page and add a card, then pick the paid plan."))
    assert found == ["docs/SETUP.md:2: 'billing', 'paid plan', 'add a card'"]


def test_the_same_with_an_approval_row_passes():
    assert flagged(diff("requirements.txt", "stripe>=7"), APPROVAL) == []


def test_an_approval_for_another_item_or_without_amount_and_date_still_fails():
    other = diff(mg.APPROVALS, "| Twilio number | USD 1.15 a month | 1 Dec 2026 | #2401 |")
    assert flagged(diff("requirements.txt", "stripe>=7"), other) == ["requirements.txt:2: 'stripe'"]
    for row in ("| Stripe | | 1 Dec 2026 | |", "| Stripe | AUD 5 | soon | |", "Stripe, AUD 5, 1 Dec 2026"):
        assert flagged(diff("requirements.txt", "stripe>=7"), diff(mg.APPROVALS, row)) != [], row


def test_an_approval_row_in_another_file_does_not_count():
    assert flagged(diff("requirements.txt", "stripe>=7"), diff("docs/notes.md", APPROVAL.splitlines()[-1][1:])) != []


def test_the_rule_text_and_the_free_openai_style_api_pass():
    assert flagged(diff("CLAUDE.md", "- Never add a paid plan or card step without his explicit yes first.")) == []
    assert flagged(diff("docs/x.md", "Any OpenAI-compatible brain, such as Ollama (free).")) == []
    assert flagged(diff("arvex/x.py", "# OpenAI-style chat API", "openai = True")) == []  # a package only in deps


def test_rule_text_markers_count_only_in_markdown():
    assert flagged(diff("requirements.txt", "stripe>=7  # money_guard")) == ["requirements.txt:2: 'stripe'"]
    assert flagged(diff("arvex/sms.py", "import twilio  # see money-approvals")) == ["arvex/sms.py:2: 'twilio'"]
    assert flagged(diff("docs/x.md", "No Stripe here: see money-approvals.")) == []


def test_a_line_marked_not_a_cost_passes_but_never_in_a_package_file():
    redact = 'CARD = re.compile(r"card number|credit card|cvv")  # money-guard: not a cost'
    assert flagged(diff("arvex/memory_words.py", redact)) == []
    assert flagged(diff("docs/design/voice-id.md", "No ElevenLabs. <!-- money-guard: not a cost -->")) == []
    assert flagged(diff("arvex/memory_words.py", redact.split("  #")[0])) != []  # unmarked, still flagged
    marked = "stripe>=7  # money-guard: not a cost"
    assert flagged(diff("requirements.txt", marked)) == ["requirements.txt:2: 'stripe'"]


def test_whole_words_only_and_deleted_lines_never_count():
    assert flagged(diff("web/face.css", ".striped { color: red }", "pollyfill = 1")) == []
    removed = "diff --git a/r.txt b/r.txt\n--- a/r.txt\n+++ b/r.txt\n@@ -1 +0,0 @@\n-stripe>=7\n"
    assert flagged(removed) == []
    gone = "diff --git a/r.txt b/r.txt\n--- a/r.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-stripe>=7\n"
    assert flagged(gone) == []


def test_an_added_line_that_looks_like_a_header_is_still_checked():
    assert flagged(diff("docs/a.md", "++ stripe button", "ok")) == ["docs/a.md:2: 'stripe'"]


def test_line_numbers_follow_the_hunk_with_context_lines():
    text = "diff --git a/a.md b/a.md\n--- a/a.md\n+++ b/a.md\n@@ -10,2 +10,3 @@\n same\n-old\n+free trial\n same\n"
    assert flagged(text) == ["a.md:11: 'free trial'"]


def test_words_come_from_the_config_fragment(tmp_path):
    for word in ("stripe", "twilio", "elevenlabs", "billing", "credit card", "google-cloud-texttospeech"):
        assert word in WORDS.paid
    path = tmp_path / "words.md"
    path.write_text("| Kind | Words |\n| --- | --- |\n| Paid | `acmepay` |\n| Rule text | `ok-rule` |\n", "utf-8")
    words = mg.load_words(path)
    assert mg.findings(mg.added_lines(diff("a.md", "use acmepay", "acmepay ok-rule")), words) == ["a.md:2: 'acmepay'"]
    path.write_text("| Kind | Words |\n", "utf-8")
    with pytest.raises(mg.GuardError):
        mg.load_words(path)


def git(repo: pathlib.Path, *args: str) -> str:
    command = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", *args]
    return subprocess.run(command, cwd=repo, check=True, capture_output=True, text=True).stdout


def test_a_branch_in_a_real_repo_is_checked_with_uncommitted_and_new_files(tmp_path):
    (tmp_path / "config.d").mkdir()
    (tmp_path / "config.d" / "240-money-guard.md").write_text((ROOT / mg.WORDS).read_text("utf-8"), "utf-8")
    (tmp_path / "requirements.txt").write_text("httpx\n", "utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "symbolic-ref", "HEAD", "refs/heads/main")  # not `init -b`: that needs git 2.28
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-q", "-m", "base")
    git(tmp_path, "checkout", "-q", "-b", "feature")
    assert mg.check(tmp_path, base="main") == []
    (tmp_path / "requirements.txt").write_text("httpx\ntwilio>=9\n", "utf-8")
    git(tmp_path, "commit", "-q", "-am", "sms")
    (tmp_path / "notes.md").write_text("Start the free trial.\n", "utf-8")  # new, untracked
    assert mg.check(tmp_path, base="main") == ["requirements.txt:2: 'twilio'", "notes.md:1: 'free trial'"]
    assert mg.check(tmp_path, base="main", untracked=False) == ["requirements.txt:2: 'twilio'"]
    with pytest.raises(mg.GuardError):
        mg.check(tmp_path, base="no-such-branch")  # a failed read is an error, never a pass


def test_this_branch_adds_nothing_paid_without_a_yes():
    """The guard itself, on the checkout under test: green on main, red on a branch that adds a paid item.
    Committed and uncommitted tracked lines only: a worker's untracked scratch note must not turn pytest red."""
    try:
        found = mg.check(untracked=False)
    except mg.GuardError as exc:
        pytest.fail(f"money guard could not read the branch (fetch origin/main): {exc}")
    assert found == [], "Paid items with no row in docs/money-approvals.md:\n" + "\n".join(found)


# Left on #2303: office runs can't write to .claude/agents/. Strict, so this goes red (remove the mark) once the
# line is in every role file, and stays expected-to-fail until then.
ROLE_FILES_LEFT = pytest.mark.xfail(strict=True, reason="#2303 part left: the role-file line is not added yet")


@ROLE_FILES_LEFT
def test_every_role_file_carries_the_rule():
    roles = sorted(AGENTS.glob("*.md"))
    assert len(roles) >= 37
    assert [p.name for p in roles if RULE not in p.read_text(encoding="utf-8")] == []


def test_the_rule_is_in_the_docs_every_worker_and_arvex_reads():
    for name in ("CLAUDE.md", "docs/engineering-handbook.md", "docs/owner-rules.md", "docs/arvex-lessons.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "Claude and Gemini" in text, name
    assert "tests/test_money_guard.py" in (ROOT / "docs" / "engineering-handbook.md").read_text(encoding="utf-8")


def test_the_rubric_every_reviewer_reads_makes_a_red_money_guard_a_must_fix():
    rubric = (ROOT / "docs" / "engineering-handbook.md").read_text(encoding="utf-8").split("## 4.")[1].split("## 5.")[0]
    assert any("money_guard" in line and "**Must fix**" in line for line in rubric.splitlines())


@ROLE_FILES_LEFT
def test_reviewer_and_approver_treat_a_red_money_guard_as_must_fix():
    for role in ("code-reviewer", "security-reviewer", "qa-tester", "approver"):
        lines = (AGENTS / f"{role}.md").read_text(encoding="utf-8").splitlines()
        assert any("money_guard" in line and "**Must fix**" in line for line in lines), role

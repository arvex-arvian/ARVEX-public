import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from approver_shortcut import existing, is_approve, load_comments  # noqa: E402

SCRIPT = Path(__file__).parent.parent / "scripts" / "approver_shortcut.py"
HEAD = "a" * 40
OLD = "b" * 40


def verdict(sha, line, user="github-actions[bot]", heading="### approver", when="2026-10-26T03:00:00Z"):
    return {"user": {"login": user}, "created_at": when,
            "body": f"{heading}\nReviewed: {sha}\n\n1. ✅ Scope\n\n{line}"}


# The same table as the approval gate's own test (tests/test_approval_gate.py).
@pytest.mark.parametrize(("line", "approved"), [
    ("VERDICT: APPROVE", True),
    ("VERDICT: APPROVE.", True),
    ("VERDICT: APPROVE. Small, well-scoped change.", True),
    ("VERDICT: APPROVE — checks pass", True),
    ("VERDICT: APPROVE with one nit", True),
    ("VERDICT: APPROVED", False),
    ("VERDICT: APPROVE_LATER", False),
    ("VERDICT: APPROVE-WITH-CHANGES", False),
    ("VERDICT: APPROVE/REJECT", False),
    ("VERDICT: APPROVE?", False),
    ("VERDICT: APPROVE or CHANGES REQUESTED", False),
    ("VERDICT: APPROVEé", False),
    ("VERDICT: CHANGES REQUESTED", False),
    ("Verdict: approve", False),
])
def test_reads_a_verdict_like_the_gate(line, approved):
    assert is_approve(f"### approver\nReviewed: {HEAD}\n\n{line}") is approved


def test_the_last_verdict_line_and_the_latest_comment_decide():
    assert not is_approve("VERDICT: APPROVE\n\nVERDICT: CHANGES REQUESTED\n1. fix it")
    comments = [verdict(HEAD, "VERDICT: CHANGES REQUESTED"), verdict(HEAD, "VERDICT: APPROVE.")]
    assert existing(comments, HEAD)["approve"] is True
    # A later CHANGES REQUESTED on the same commit is never skipped: asking again gets a real look.
    assert existing(list(reversed(comments)), HEAD)["found"] is False


def test_only_a_bot_approver_comment_for_this_commit_counts():
    assert not existing([verdict(OLD, "VERDICT: APPROVE")], HEAD)["found"]
    assert not existing([verdict(HEAD, "VERDICT: APPROVE", user="someone")], HEAD)["found"]
    assert not existing([verdict(HEAD, "VERDICT: APPROVE", heading="### code-reviewer")], HEAD)["found"]
    # A quoted sha inside other text isn't a Reviewed line.
    quoted = {"user": {"login": "github-actions[bot]"},
              "body": f"### approver\nI looked at Reviewed: {HEAD}\nVERDICT: APPROVE"}
    assert not existing([quoted], HEAD)["found"]
    again = existing([verdict(HEAD, "VERDICT: CHANGES REQUESTED")], HEAD)
    assert not again["found"] and "CHANGES REQUESTED" in again["reason"]


def test_reads_concatenated_pages():
    pages = json.dumps([verdict(OLD, "VERDICT: APPROVE")]) + "\n" + json.dumps([verdict(HEAD, "VERDICT: APPROVE")])
    assert len(load_comments(pages)) == 2
    assert load_comments("") == []


def run(tmp_path, comments_text, head=HEAD):
    path = tmp_path / "comments.json"
    path.write_text(comments_text, encoding="utf-8")
    out = subprocess.run([sys.executable, "-I", str(SCRIPT), "--head", head, "--comments", str(path)],
                         capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def test_command_line(tmp_path):
    assert run(tmp_path, json.dumps([verdict(HEAD, "VERDICT: APPROVE")])) == {
        "found": True, "approve": True,
        "reason": "this commit is already approved (2026-10-26T03:00:00Z)"}
    # Broken input or a short sha means a normal approver run.
    assert run(tmp_path, "not json")["found"] is False
    assert run(tmp_path, json.dumps([verdict(HEAD, "VERDICT: APPROVE")]), head="abc")["found"] is False


# Carrying an approval forward (#501), in a real throwaway git repository.

def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout.strip()


def commit(repo, name, text, message):
    (repo / name).write_text(text, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", message)
    return git(repo, "rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "t@example.com")
    git(repo, "config", "user.name", "t")
    commit(repo, "app.py", "a = 1\n", "main 1")
    git(repo, "checkout", "-q", "-b", "pr")
    approved = commit(repo, "feature.py", "f = 1\n", "the PR")
    git(repo, "checkout", "-q", "main")
    commit(repo, "other.py", "o = 1\n", "main 2")
    git(repo, "checkout", "-q", "pr")
    monkeypatch.chdir(repo)
    return repo, approved


def merge_main(repo):
    git(repo, "merge", "-q", "--no-edit", "main")
    return git(repo, "rev-parse", "HEAD")


def test_a_clean_main_merge_keeps_the_approval(repo):
    from approver_shortcut import carry_forward
    repo, approved = repo
    head = merge_main(repo)
    result = carry_forward([verdict(approved, "VERDICT: APPROVE.")], head, "main")
    assert result["found"] and result["approve"] and result["carried_from"] == approved


# An "evil merge" that edits the PR's own change, even when it only re-indents a line
# (indentation changes what Python and YAML do).
@pytest.mark.parametrize("changed", ["f = 2\n", "    f = 1\n", "f  =  1\n"])
def test_a_merge_that_changes_the_prs_own_diff_needs_a_review(repo, changed):
    from approver_shortcut import carry_forward
    repo, approved = repo
    git(repo, "merge", "-q", "--no-commit", "main")
    (repo / "feature.py").write_text(changed, encoding="utf-8")
    git(repo, "add", "feature.py")
    git(repo, "commit", "-q", "--no-edit")
    head = git(repo, "rev-parse", "HEAD")
    assert not carry_forward([verdict(approved, "VERDICT: APPROVE")], head, "main")["found"]


def test_any_other_commit_or_a_newer_changes_request_needs_a_review(repo):
    from approver_shortcut import carry_forward
    repo, approved = repo
    merged = merge_main(repo)
    # The latest verdict decides: a later CHANGES REQUESTED is never carried over.
    later = [verdict(approved, "VERDICT: APPROVE"), verdict(approved, "VERDICT: CHANGES REQUESTED")]
    assert not carry_forward(later, merged, "main")["found"]
    # A plain commit after the approval, even one that only touches main's files.
    head = commit(repo, "other.py", "o = 2\n", "sneaky")
    assert not carry_forward([verdict(approved, "VERDICT: APPROVE")], head, "main")["found"]
    # The same commit, or no verdict at all.
    assert not carry_forward([verdict(approved, "VERDICT: APPROVE")], approved, "main")["found"]
    assert not carry_forward([], merged, "main")["found"]


def test_merging_a_branch_other_than_main_needs_a_review(repo):
    from approver_shortcut import carry_forward
    repo, approved = repo
    git(repo, "checkout", "-q", "-b", "side", "main")
    commit(repo, "side.py", "s = 1\n", "side")
    git(repo, "checkout", "-q", "pr")
    git(repo, "merge", "-q", "--no-edit", "side")
    head = git(repo, "rev-parse", "HEAD")
    assert not carry_forward([verdict(approved, "VERDICT: APPROVE")], head, "main")["found"]


def test_carry_on_the_command_line(repo, tmp_path):
    repo, approved = repo
    head = merge_main(repo)
    path = tmp_path / "comments.json"
    path.write_text(json.dumps([verdict(approved, "VERDICT: APPROVE")]), encoding="utf-8")
    out = subprocess.run([sys.executable, "-I", str(SCRIPT), "--head", head, "--comments", str(path),
                          "--carry-base", "main"], capture_output=True, text=True, check=True, cwd=repo)
    assert json.loads(out.stdout)["carried_from"] == approved
    # The comment it writes is one the approval gate accepts for the new head.
    from approver_shortcut import existing
    note = tmp_path / "verdict.md"
    subprocess.run([sys.executable, "-I", str(SCRIPT), "--head", head, "--comments", str(path), "--carry-base", "main",
                    "--comment-file", str(note), "--ci", "CI passed."], check=True, cwd=repo, capture_output=True)
    body = note.read_text(encoding="utf-8")
    assert "CI passed." in body
    assert existing([{"user": {"login": "github-actions[bot]"}, "body": body}], head) == {
        "found": True, "approve": True, "reason": "this commit is already approved (?)"}
    # Without --carry-base it only looks for a verdict on this very commit.
    out = subprocess.run([sys.executable, "-I", str(SCRIPT), "--head", head, "--comments", str(path)],
                         capture_output=True, text=True, check=True, cwd=repo)
    assert json.loads(out.stdout)["found"] is False


# Our own Gitea (#123): the office posts as other logins there, and one review per commit.

def test_gitea_bot_verdicts_count_only_on_a_self_hosted_server(monkeypatch):
    comments = [verdict(HEAD, "VERDICT: APPROVE", user="gitea-actions")]
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    assert not existing(comments, HEAD)["found"]  # anyone could register that name on github.com
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://gitea-host.example-tailnet.ts.net:8443")  # made-up tailnet
    assert existing(comments, HEAD)["found"]
    assert existing([verdict(HEAD, "VERDICT: APPROVE", user="arvex-bot")], HEAD)["found"]
    assert not existing([verdict(HEAD, "VERDICT: APPROVE", user="dilshan")], HEAD)["found"]


def test_any_verdict_on_this_commit_stops_a_second_desk():
    from approver_shortcut import any_verdict
    changes = any_verdict([verdict(HEAD, "VERDICT: CHANGES REQUESTED\n1. Get CI green.")], HEAD)
    assert changes["found"] and not changes["approve"]
    assert any_verdict([verdict(HEAD, "VERDICT: APPROVE")], HEAD)["approve"]
    # An older commit, a reviewer's comment or a stranger's fake verdict is not a verdict on this commit.
    assert not any_verdict([verdict(OLD, "VERDICT: APPROVE")], HEAD)["found"]
    assert not any_verdict([verdict(HEAD, "VERDICT: APPROVE", heading="### code-reviewer")], HEAD)["found"]
    assert not any_verdict([verdict(HEAD, "VERDICT: APPROVE", user="someone")], HEAD)["found"]


@pytest.mark.parametrize(("role", "text", "must_fix"), [
    ("code-reviewer", "**Must fix**\n- None.\n\n**Should fix**\n- a name", False),
    ("code-reviewer", "No Must fix items.", False),
    ("code-reviewer", "**Must fix**\n1. app.py:3 crashes on an empty list", True),
    ("security-reviewer", "Nothing security-relevant.", False),
    ("qa-tester", "1. ✅ criterion\n\n**Ready**", False),
    ("qa-tester", "1. ❌ criterion\n\n**Not ready**", True),
])
def test_a_reviewer_that_already_reviewed_this_commit_is_not_run_again(role, text, must_fix):
    from approver_shortcut import role_review
    comments = [{"user": {"login": "github-actions[bot]"}, "body": f"### {role}\nReviewed: {HEAD}\n\n{text}"}]
    result = role_review(comments, role, HEAD)
    assert result["found"] and result["must_fix"] is must_fix and "already reviewed" in result["reason"]
    # Another commit, or another role's comment, means a real review.
    assert not role_review(comments, role, OLD)["found"]
    assert not role_review(comments, "approver", HEAD)["found"]


def test_review_checks_on_the_command_line(tmp_path):
    path = tmp_path / "comments.json"
    body = f"### qa-tester\nReviewed: {HEAD}\n\n**Not ready**"
    path.write_text(json.dumps([{"user": {"login": "github-actions[bot]"}, "body": body},
                                verdict(HEAD, "VERDICT: CHANGES REQUESTED")]), encoding="utf-8")

    def ask(*extra):
        out = subprocess.run([sys.executable, "-I", str(SCRIPT), "--head", HEAD, "--comments", str(path), *extra],
                             capture_output=True, text=True, check=True)
        return json.loads(out.stdout)

    assert ask("--role", "qa-tester")["must_fix"] is True and ask("--role", "qa-tester")["found"] is True
    assert ask("--any-verdict")["found"] is True
    assert ask()["found"] is False  # the plain check still keeps only an APPROVE
    # A role name that isn't one reads as "not reviewed yet", so the reviewer runs.
    assert ask("--role", "qa-tester; rm -rf /") == {
        "found": False, "approve": False, "must_fix": True, "reason": "could not read the verdicts (ValueError)"}

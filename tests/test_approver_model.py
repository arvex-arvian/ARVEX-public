import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
from approver_model import choose, risky_path, security_flagged  # noqa: E402

SCRIPT = Path(__file__).parent.parent / "scripts" / "approver_model.py"


@pytest.mark.parametrize("path", [
    ".github/workflows/office-review.yml", ".claude/agents/approver.md", "scripts/run.bat",
    "arvex/tools/email.py", "arvex/vault/credman.py", "arvex/config.py", "arvex/server.py",
    "arvex/hub.py", "arvex/audio.py", "arvex/stt.py", "arvex/wake.py", "arvex/brain.py",
    "arvex/brain/claude.py", "arvex/brain/toolcalls.py",
    ".env.example", "requirements.txt", "pyproject.toml", "CLAUDE.md", "setup.ps1",
    "web/secrets.js", "docs/../arvex/server.py", "arvex/assistant.py", "arvex/memory.py",
    "arvex/store.py", "arvex/console.py", "arvex/voices.py", "arvex/tts.py", "arvex/main.py",
    "arvex/startup/serving.py", "arvex/startup/wiring.py", "arvex/startup/speaker.py", "arvex/startup/faces.py",
])
def test_risky_paths_get_the_strong_model(path):
    assert risky_path(path)
    assert choose(["web/face.js", path], flagged=False)[0] == "strong"


@pytest.mark.parametrize("path", [
    "web/face.js", "web/index.html", "arvex/commands.py", "arvex/screens.py", "arvex/opening.py",
    "tests/test_tts.py", "docs/design/face.md", "README.md", "data/vocabulary.txt",
])
def test_ordinary_paths_get_the_cheap_model(path):
    assert not risky_path(path)
    kind, reason = choose([path], flagged=False)
    assert kind == "cheap" and "1 files" in reason


def test_a_security_flag_or_an_empty_list_gets_the_strong_model():
    assert choose(["web/face.js"], flagged=True)[0] == "strong"
    assert choose([], flagged=False)[0] == "strong"
    assert choose(["", "  "], flagged=False)[0] == "strong"


def test_the_reason_names_the_risky_files():
    kind, reason = choose([".github/a.yml", ".github/b.yml", "scripts/c.py", "arvex/server.py"], False)
    assert kind == "strong" and ".github/a.yml" in reason and "1 more" in reason


def test_security_comment_flags_only_a_real_must_fix():
    assert security_flagged("### security-reviewer\n**Must fix**\n1. token logged")
    assert security_flagged("High → Must fix: the server listens on 0.0.0.0")
    assert not security_flagged("### security-reviewer\nNo Must fix items. Nothing security-relevant.")
    assert not security_flagged("Must fix: none")
    assert not security_flagged("**Must fix**: None.")
    assert not security_flagged("- No Must fix items.")
    assert not security_flagged("**Must fix**\n- None.\n\n**Should fix**\n1. tidy up")
    assert security_flagged("**Must fix**\n1. the token is logged")
    assert not security_flagged("No Must fix. Nothing here reaches the mic, secrets or the local server.")
    # Other words on the line don't hide a real finding.
    assert security_flagged("**Must fix**: arvex/server.py:40 accepts sockets with no Origin header")
    assert security_flagged("Must fix: nothing checks the token, so anyone can connect")
    assert not security_flagged("### security-reviewer\nShould fix: tighten the regex.")


def run(stdin, *args):
    out = subprocess.run([sys.executable, "-I", str(SCRIPT), *args], input=stdin,
                         capture_output=True, text=True, check=True)
    return out.stdout.strip()


def test_command_line(tmp_path):
    assert run("web/face.js\n").startswith("cheap ")
    assert run("web/face.js\n", "--security-flagged", "true").startswith("strong ")
    comment = tmp_path / "sec.md"
    comment.write_text("**Must fix**\n1. leaked key", encoding="utf-8")
    assert run("web/face.js\n", "--security-comment", str(comment)).startswith("strong ")
    # No security comment yet, or a missing comment file, fails closed.
    empty = tmp_path / "empty.md"
    empty.write_text("", encoding="utf-8")
    assert run("web/face.js\n", "--security-comment", str(empty)).startswith("strong ")
    assert run("web/face.js\n", "--security-comment", str(tmp_path / "nope.md")).startswith("strong ")


def test_any_risky_for_the_security_re_review():
    assert run("web/face.js\ntests/test_face.py\n", "--any-risky") == "false"
    assert run("web/face.js\narvex/server.py\n", "--any-risky") == "true"
    assert run("", "--any-risky") == "false"


def test_only_a_risky_file_list_gives_the_reason_the_workflows_match():
    # office-review.yml and role-labels.yml let an approver re-check use the cheaper model only when
    # the strong pick starts "strong it touches": a security flag or a failed check must never match.
    assert " ".join(choose(["arvex/server.py"], False)).startswith("strong it touches")
    assert not " ".join(choose(["arvex/server.py"], True)).startswith("strong it touches")
    assert not " ".join(choose([], False)).startswith("strong it touches")


def test_a_pr_for_an_opus_ticket_keeps_the_strong_approver():
    kind, reason = choose(["arvex/skills/coin.py"], False, True)
    assert kind == "strong" and reason == "the PR is for an opus ticket"
    # Not "strong it touches ...", so a re-check of fix commits can't lower it.
    assert choose(["scripts/x.py"], False, True)[1] == reason
    assert choose(["arvex/skills/coin.py"], False)[0] == "cheap"
    assert choose(["arvex/skills/coin.py"], True, True)[1] == "the security reviewer flagged a Must fix"


def test_the_files_split_out_of_risky_modules_are_risky_too():
    """#2219: main_reexports.py, console_window.py and winman_win32.py came out of risky modules (#1798)."""
    for path in ("arvex/main_reexports.py", "arvex/console_window.py", "arvex/winman_win32.py"):
        assert risky_path(path), path
        assert (SCRIPT.parents[1] / path).is_file(), path  # a rename would leave the list pointing at nothing

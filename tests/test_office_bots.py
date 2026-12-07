"""Who the office is (#123): one list for scripts and workflows, with Gitea's logins only on our own server."""

import importlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import office_bots  # noqa: E402

GITHUB = {"GITHUB_SERVER_URL": "https://github.com"}
GITEA = {"GITHUB_SERVER_URL": "https://gitea-host.example-tailnet.ts.net:8443"}  # a made-up tailnet


@pytest.mark.parametrize(("url", "hosted"), [
    ("https://github.com", False), ("https://github.com/", False), ("HTTPS://GITHUB.COM", False), ("", False),
    ("https://gitea-host.example-tailnet.ts.net:8443", True), ("http://127.0.0.1:3000", True),
])
def test_only_a_server_other_than_github_is_self_hosted(url, hosted):
    assert office_bots.self_hosted({"GITHUB_SERVER_URL": url}) is hosted
    assert office_bots.self_hosted({}) is False  # local runs and tests count as GitHub


def test_without_a_server_url_the_gitea_url_decides():
    # A script started by hand on the PC has no GITHUB_SERVER_URL (#924).
    assert office_bots.self_hosted({}) is False  # none set
    assert office_bots.self_hosted({"GITHUB_SERVER_URL": "", "GITEA_URL": "  "}) is False
    assert office_bots.self_hosted({"GITEA_URL": "http://127.0.0.1:3000"}) is True  # only GITEA_URL
    assert office_bots.self_hosted({"GITHUB_SERVER_URL": "", "ARVEX_GITEA_URL": "http://127.0.0.1:3000"}) is True
    assert office_bots.self_hosted({**GITHUB, "GITEA_URL": "http://127.0.0.1:3000"}) is False  # GitHub wins
    assert office_bots.self_hosted({**GITEA, "GITEA_URL": "http://127.0.0.1:3000"}) is True  # Gitea URL
    only_gitea = {"GITEA_URL": "http://127.0.0.1:3000"}
    assert office_bots.commenters(only_gitea) == {"github-actions[bot]", "arvex-bot", "gitea-actions"}
    assert {"arvex-bot", "gitea-actions"} <= office_bots.logins(only_gitea)
    assert office_bots.commenters({**GITHUB, **only_gitea}) == {"github-actions[bot]"}


def test_gitea_logins_count_only_on_our_own_server():
    # On github.com anyone could register "arvex-bot", and an approval must never be read from them.
    assert office_bots.commenters(GITHUB) == {"github-actions[bot]"}
    assert office_bots.commenters(GITEA) == {"github-actions[bot]", "arvex-bot", "gitea-actions"}
    assert office_bots.logins(GITHUB) == {"github-actions[bot]", "github-actions", "app/github-actions"}
    assert {"arvex-bot", "gitea-actions"} <= office_bots.logins(GITEA)
    assert "dilshan" not in office_bots.logins(GITEA)


def run_cli(*args, env):
    return subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "office_bots.py"), *args],
                          capture_output=True, text=True, env={**os.environ, **env})


def test_command_line():
    assert run_cli(env=GITEA).stdout.strip() == "arvex-bot,gitea-actions,github-actions[bot]"
    assert run_cli(env=GITHUB).stdout.strip() == "github-actions[bot]"
    assert run_cli("--is-bot", "gitea-actions", env=GITEA).returncode == 0
    assert run_cli("--is-bot", "gitea-actions", env=GITHUB).returncode == 1
    assert run_cli("--is-bot", "app/github-actions", env=GITHUB).returncode == 0
    assert run_cli("--is-bot", "dilshan", env=GITEA).returncode == 1


def test_the_office_s_own_gitea_comments_are_not_outside_activity(monkeypatch):
    # Otherwise every office comment on Gitea would wake the marketing-manager (a Claude run) each hour.
    monkeypatch.setenv("GITHUB_SERVER_URL", GITEA["GITHUB_SERVER_URL"])
    from scripts import outside_activity
    oa = importlib.reload(outside_activity)
    try:
        assert not oa.is_outside("gitea-actions", "dilshan") and not oa.is_outside("arvex-bot", "dilshan")
        assert oa.is_outside("stranger", "dilshan")
        monkeypatch.setenv("GITHUB_SERVER_URL", GITHUB["GITHUB_SERVER_URL"])
        assert importlib.reload(outside_activity).is_outside("gitea-actions", "dilshan")
    finally:
        monkeypatch.delenv("GITHUB_SERVER_URL")
        importlib.reload(outside_activity)


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash") or not shutil.which("python3"),
                    reason="the runner's bash and python3 (Linux CI)")
def test_use_gh_puts_the_stand_in_on_path_and_names_the_bots(tmp_path):
    temp, path_file, env_file = tmp_path / "temp", tmp_path / "path", tmp_path / "env"
    temp.mkdir()
    env = {**os.environ, **GITEA, "RUNNER_TEMP": str(temp), "GITHUB_PATH": str(path_file),
           "GITHUB_ENV": str(env_file)}
    subprocess.run(["bash", str(ROOT / "scripts" / "gitea" / "use-gh.sh")], env=env, check=True,
                   capture_output=True, text=True)
    assert path_file.read_text().strip() == str(temp / "gitea-gh")
    assert (temp / "gitea-gh" / "gh").read_bytes() == (ROOT / "scripts" / "gitea" / "gh").read_bytes()
    assert os.access(temp / "gitea-gh" / "gh", os.X_OK)
    rules = ROOT / "scripts" / "gitea" / "milestone_rules.py"  # gh reads it from its own folder (#1594)
    assert (temp / "gitea-gh" / "milestone_rules.py").read_bytes() == rules.read_bytes()
    assert env_file.read_text().strip() == "OFFICE_BOTS=arvex-bot,gitea-actions,github-actions[bot]"


def test_the_owner_person_comes_from_office_owner_first():
    # On Gitea the repo is arvex/ARVEX but Dilshan signs in as dilshan (Part of #123).
    assert office_bots.owner("arvex/ARVEX", {"OFFICE_OWNER": "dilshan"}) == "dilshan"
    assert office_bots.owner("arvex/ARVEX", {"OFFICE_OWNER": "  "}) == "arvex"
    assert office_bots.owner("arvex-arvian/ARVEX", {}) == "arvex-arvian"  # GitHub: unchanged


def test_scripts_never_use_the_bare_repo_owner_for_a_person():
    from pathlib import Path

    scripts = Path(__file__).resolve().parent.parent / "scripts"
    for path in scripts.glob("*.py"):
        if path.name in ("office_health.py", "office_board.py", "office_bots.py"):
            continue  # repo checks (forks, board), and the fallback itself
        assert 'repo.split("/")[0]' not in path.read_text(encoding="utf-8"), path.name

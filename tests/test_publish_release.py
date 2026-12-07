"""publish-release.yml (#93): every new release gets the Windows installer and its SHA-256.

The shell steps run here against a fake `gh` and a throwaway git repo; the Windows job's promises are read
from the file, since Inno Setup only runs on Windows.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TEXT = (ROOT / ".github" / "workflows" / "publish-release.yml").read_text(encoding="utf-8")
needs_bash = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs bash")

FAKE_GH = """#!/usr/bin/env bash
# Logs each call; a release "exists" when $RELEASED is set, and its notes are $RELEASE_BODY_FILE.
echo "$*" >> "$GH_LOG"
if [ "$1 $2" = "release view" ]; then
  if [ -z "$RELEASED" ]; then echo "release not found" >&2; exit 1; fi
  case "$*" in *"--json body"*) cat "$RELEASE_BODY_FILE";; esac
fi
exit "${GH_EXIT:-0}"
"""


def job(name: str) -> str:
    body = TEXT.split("\njobs:\n", 1)[1]
    found = re.search(rf"^  {name}:\n(?:(?!  [a-z]).*\n?)*", body, re.M)
    assert found, name
    return found.group(0)


def step_script(job_name: str, step_name: str) -> str:
    step = job(job_name).split(f"- name: {step_name}\n", 1)[1]
    script = step.split("run: |\n", 1)[1]
    return textwrap.dedent(re.split(r"\n      - ", script, maxsplit=1)[0])


def run_step(script: str, cwd: Path, tmp_path: Path, **env: str) -> tuple[subprocess.CompletedProcess, str, str]:
    """Run a step's script with the fake gh first on PATH. Returns the result, its outputs and the gh calls."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    gh = bin_dir / "gh"
    gh.write_text(FAKE_GH, encoding="utf-8")
    gh.chmod(0o755)
    files = {name: tmp_path / name for name in ("out", "summary", "gh.log")}
    for f in files.values():
        f.write_text("", encoding="utf-8")
    full_env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "RUNNER_TEMP": str(tmp_path),
                "GITHUB_OUTPUT": str(files["out"]), "GITHUB_STEP_SUMMARY": str(files["summary"]),
                "GH_LOG": str(files["gh.log"]), "GITHUB_REPOSITORY": "arvex/ARVEX", "GITHUB_EVENT_NAME": "push",
                "RELEASED": "", "TAG_INPUT": "", **env}
    result = subprocess.run(["bash", "-e", "-o", "pipefail", "-c", script], cwd=cwd, env=full_env,
                            capture_output=True, text=True)
    return result, files["out"].read_text(encoding="utf-8"), files["gh.log"].read_text(encoding="utf-8")


@pytest.fixture
def repo(tmp_path):
    """A clone with pyproject 1.2.3 and its changelog entry, and an origin with no tags."""
    origin, clone = tmp_path / "origin.git", tmp_path / "clone"

    def git(*args, cwd=None):
        subprocess.run(["git", *args], cwd=cwd or clone, check=True, capture_output=True)

    git("init", "-q", "--bare", str(origin), cwd=tmp_path)
    git("clone", "-q", str(origin), str(clone), cwd=tmp_path)
    (clone / "scripts").mkdir()
    shutil.copy2(ROOT / "scripts" / "release_notes.py", clone / "scripts" / "release_notes.py")
    (clone / "pyproject.toml").write_text('[project]\nversion = "1.2.3"\n', encoding="utf-8")
    (clone / "CHANGELOG.md").write_text("# Changelog\n\n## [1.2.3] - 2026-11-12\n\n- Things.\n", encoding="utf-8")
    git("add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "-m", "1.2.3")
    return clone


PUBLISH = ("publish", "Publish the release if it is new")


@needs_bash
def test_a_new_release_hands_its_tag_to_the_installer_job(repo, tmp_path):
    result, out, calls = run_step(step_script(*PUBLISH), repo, tmp_path)
    assert result.returncode == 0, result.stderr
    assert "release create v1.2.3" in calls
    assert out == "tag=v1.2.3\n"


@pytest.mark.parametrize(("event", "rebuilds"), [("push", False), ("workflow_run", False),
                                                 ("workflow_dispatch", True)])
@needs_bash
def test_an_existing_release_is_rebuilt_only_by_run_workflow(repo, tmp_path, event, rebuilds):
    notes = tmp_path / "body.md"
    notes.write_text("- Things.\n", encoding="utf-8")
    result, out, calls = run_step(step_script(*PUBLISH), repo, tmp_path, GITHUB_EVENT_NAME=event, RELEASED="1",
                                  RELEASE_BODY_FILE=str(notes))
    assert result.returncode == 0, result.stderr
    assert "release create" not in calls
    assert out == ("tag=v1.2.3\n" if rebuilds else "")


@needs_bash
def test_run_workflow_with_a_tag_rebuilds_that_release_only(repo, tmp_path):
    result, out, calls = run_step(step_script(*PUBLISH), repo, tmp_path, GITHUB_EVENT_NAME="workflow_dispatch",
                                  RELEASED="1", TAG_INPUT="v0.0.9")
    assert result.returncode == 0, result.stderr
    assert out == "tag=v0.0.9\n"
    assert calls.splitlines() == ["release view v0.0.9 --repo arvex/ARVEX --json tagName"]


@pytest.mark.parametrize("bad", ["v1.2", "1.2.3", "v1.2.3; rm -rf /", "v1.2.3\nv9.9.9", "main"])
@needs_bash
def test_run_workflow_refuses_a_tag_that_is_not_a_version(repo, tmp_path, bad):
    result, out, calls = run_step(step_script(*PUBLISH), repo, tmp_path, GITHUB_EVENT_NAME="workflow_dispatch",
                                  RELEASED="1", TAG_INPUT=bad)
    assert result.returncode == 1 and "::error::" in result.stdout
    assert out == "" and calls == ""


@needs_bash
def test_run_workflow_with_a_tag_that_has_no_release_fails_and_says_so(repo, tmp_path):
    result, out, calls = run_step(step_script(*PUBLISH), repo, tmp_path, GITHUB_EVENT_NAME="workflow_dispatch",
                                  TAG_INPUT="v0.0.9")
    assert result.returncode == 1
    assert "There is no release v0.0.9" in result.stdout and "release not found" in result.stderr
    assert out == "" and "release create" not in calls


@needs_bash
def test_build_step_fails_when_the_installer_was_not_made(tmp_path):
    # A wrong version at the tag builds ARVEX-Setup-<other>.exe: the step must fail, not upload nothing.
    (tmp_path / "bin").mkdir()
    python = tmp_path / "bin" / "python"
    python.write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    python.chmod(0o755)
    work = tmp_path / "work"
    (work / "build" / "installer").mkdir(parents=True)
    (work / "build" / "installer" / "ARVEX-Setup-1.2.2.exe").write_bytes(b"MZ")
    script = step_script("installer", "Build the installer")
    result, _, _ = run_step(script, work, tmp_path, TAG="v1.2.3")
    assert result.returncode == 1 and "::error::" in result.stdout and "ARVEX-Setup-1.2.3.exe" in result.stdout

    (work / "build" / "installer" / "ARVEX-Setup-1.2.3.exe").write_bytes(b"MZ")  # built, but no checksum
    assert run_step(script, work, tmp_path, TAG="v1.2.3")[0].returncode == 1
    (work / "build" / "installer" / "ARVEX-Setup-1.2.3.exe.sha256").write_text("ab  x\n", encoding="utf-8")
    assert run_step(script, work, tmp_path, TAG="v1.2.3")[0].returncode == 0


@needs_bash
def test_attach_replaces_both_files_and_a_failed_upload_fails_the_job(tmp_path):
    script = step_script("installer", "Attach it to the release")
    result, _, calls = run_step(script, tmp_path, tmp_path, TAG="v1.2.3")
    assert result.returncode == 0, result.stderr
    exe = "build/installer/ARVEX-Setup-1.2.3.exe"
    assert calls.splitlines() == [f"release upload v1.2.3 {exe} {exe}.sha256 --clobber --repo arvex/ARVEX"]
    assert "Attached ARVEX-Setup-1.2.3.exe" in (tmp_path / "summary").read_text(encoding="utf-8")

    failed, _, _ = run_step(script, tmp_path, tmp_path, TAG="v1.2.3", GH_EXIT="1")
    assert failed.returncode == 1
    assert (tmp_path / "summary").read_text(encoding="utf-8") == ""


@needs_bash
def test_a_failed_build_says_the_installer_is_missing(tmp_path):
    step = job("installer").split("- name: Say the installer is missing\n", 1)[1]
    assert step.lstrip().startswith("if: failure()\n")
    result, _, _ = run_step(step_script("installer", "Say the installer is missing"), tmp_path, tmp_path, TAG="v1.2.3")
    assert result.returncode == 0 and "::error::v1.2.3 has no installer" in result.stdout
    assert "**v1.2.3 has no installer**" in (tmp_path / "summary").read_text(encoding="utf-8")


def test_the_installer_is_built_on_windows_from_the_tag_with_only_the_job_token():
    installer = job("installer")
    assert "    needs: publish\n" in installer and "    runs-on: windows-latest\n" in installer
    assert "    timeout-minutes:" in installer
    # GitHub only: our Gitea runners are Linux, and a windows-latest job there would wait for ever.
    assert "    if: needs.publish.outputs.tag != '' && github.server_url == 'https://github.com'\n" in installer
    assert "    permissions: { contents: write }\n" in installer
    assert "GH_TOKEN: ${{ github.token }}" in installer
    assert 'ref: "refs/tags/${{ needs.publish.outputs.tag }}", persist-credentials: false' in installer
    assert "python scripts/build_installer.py\n" in installer
    assert re.search(r"choco install innosetup --version \d+\.\d+\.\d+ ", installer)
    assert "secrets." not in TEXT
    assert "    outputs:\n      tag: ${{ steps.publish.outputs.tag }}\n" in job("publish")


def test_gitea_says_the_installer_is_missing_instead_of_waiting():
    step = job("publish").split("- name: Say the installer is missing on Gitea\n", 1)[1]
    assert "if: steps.publish.outputs.tag != '' && github.server_url != 'https://github.com'" in step
    assert "has no installer" in step


def test_every_action_is_pinned_by_sha():
    used = re.findall(r"uses: (\S+)", TEXT)
    assert used
    assert all(re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", u) for u in used), used


def test_run_workflow_stays_owner_only_for_the_installer_too():
    assert "github.event_name != 'workflow_dispatch' || github.actor == (vars.OFFICE_OWNER" in job("publish")
    assert "needs: publish" in job("installer")  # a skipped publish job skips the installer
    assert "TAG_INPUT: ${{ github.event_name == 'workflow_dispatch' && inputs.tag || '' }}" in job("publish")

"""The role action's artifact-service check (#1303) prints scheme, host and port only, and sends no credential."""

import os
import subprocess

from .test_role_cli import needs_bash, step_script

PROBE = "Check the artifact service can be reached"


def probe(tmp_path, results_url):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "curl").write_text('#!/bin/bash\nprintf "%s\\n" "$@" > "$CURL_ARGS"\nprintf 401\n')
    (bin_dir / "getent").write_text('#!/bin/bash\necho "100.64.0.7   $2"\n')
    for fake in ("curl", "getent"):
        (bin_dir / fake).chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "CURL_ARGS": str(tmp_path / "curl-args"),
           "ACTIONS_RESULTS_URL": results_url, "GITHUB_SERVER_URL": "https://gitea.example:8443"}
    done = subprocess.run(["bash", "-c", step_script(name=PROBE)], env=env, check=True, capture_output=True, text=True)
    args = (tmp_path / "curl-args").read_text() if (tmp_path / "curl-args").exists() else None
    return done.stdout + done.stderr, args


@needs_bash
def test_the_probe_prints_only_scheme_host_and_port(tmp_path):
    out, args = probe(tmp_path, "https://bot:s3cret@gitea.example:8443/_apis/pipelines/abc?token=t0ken")
    assert "Artifact service: https://gitea.example:8443;" in out
    assert "gitea.example resolves to: 100.64.0.7" in out and "Artifact service answered: 401" in out
    for leak in ("s3cret", "bot", "t0ken", "_apis", "abc"):
        assert leak not in out and leak not in args
    assert "https://gitea.example:8443/twirp/github.actions.results.api.v1.ArtifactService/CreateArtifact" in args
    assert "Authorization" not in args


@needs_bash
def test_an_unset_results_url_says_so_and_calls_nothing(tmp_path):
    out, args = probe(tmp_path, "")
    assert "Artifact service: unset;" in out and args is None

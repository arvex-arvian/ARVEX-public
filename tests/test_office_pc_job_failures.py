"""#1903: sort a failed job into a Gitea timeout/refused call or a real failure. Sample log lines, no Gitea."""

import importlib.util
import pathlib

import pytest

spec = importlib.util.spec_from_file_location(
    "job_failures", pathlib.Path(__file__).parents[1] / "scripts" / "office-pc" / "job_failures.py")
jf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jf)


@pytest.mark.parametrize("line", [
    'Error: Post "http://127.0.0.1:3000/api/v1/repos/arvex/ARVEX/issues": context deadline exceeded',
    "Get http://gitea: net/http: request canceled (Client.Timeout exceeded while awaiting headers)",
    "Error: connect ECONNREFUSED 127.0.0.1:3000",
    "dial tcp 127.0.0.1:3000: connect: connection refused",
    "Failed to upload artifact: Request timeout: /twirp/github.actions.results.api.v1.ArtifactService",
])
def test_gitea_timeouts_and_refused_calls(line):
    assert jf.classify("step ok\n" + line + "\n") == "timeout"


@pytest.mark.parametrize("line", [
    "result: error_max_turns",
    "Reached maximum number of turns (60)",
    "developer ran out of turns",
    "no branch pushed",
    "exit code 1",
    "FAILED tests/test_x.py::test_y - test timed out",   # a bare "timed out" is not Gitea's
    "anthropic: request timed out",
    "Error: connect ECONNREFUSED 127.0.0.1:5432",         # a test hitting a closed local port, not Gitea
    "dial tcp 127.0.0.1:6379: connect: connection refused",
    "Request timeout while calling the api",
])
def test_real_failures(line):
    assert jf.classify(line) == "real"


@pytest.mark.parametrize("line", [
    "Cannot connect to the Docker daemon at unix:///var/run/docker.sock. Is the docker daemon running?",
    "error during connect: Get \"http://%2F%2F.%2Fpipe%2FdockerDesktopLinuxEngine/v1.47/containers/json\": open",
    "Error response from daemon: No such container: GITEA-ACTIONS-TASK-123",
    "Error response from daemon: container 4f2a9c is not running",
    "failed to create container: Error response from daemon",
    "could not find an available, non-overlapping IPv4 address pool among the defaults to assign to the network",
])
def test_docker_down(line):
    """#1986: Docker was down or went away under the job."""
    assert jf.classify("step ok\n" + line + "\n") == "docker"


def test_a_docker_phrase_in_the_jobs_own_output_is_still_a_real_failure():
    """#1986 review: only the runner's own last lines count; a test that prints a Docker error stays real."""
    tail = ("FAILED tests/test_x.py - Cannot connect to the Docker daemon at unix:///var/run/docker.sock\n"
            + "".join(f"pytest line {i}\n" for i in range(12)) + "Error: Process completed with exit code 1.\n")
    assert jf.classify(tail) == "real"
    runner_end = "Cannot connect to the Docker daemon at unix:///var/run/docker.sock\n"
    assert jf.classify("step\n" * 20 + runner_end) == "docker"


@pytest.mark.parametrize("summary", [
    "FAILED tests/test_x.py::test_y - Cannot connect to the Docker daemon at unix:///var/run/docker.sock",
    "ERROR tests/test_x.py - docker: Error response from daemon: No such container: x",
    "E   RuntimeError: Cannot connect to the Docker daemon at unix:///var/run/docker.sock",
    "tests/test_x.py:12: Cannot connect to the Docker daemon"])
def test_a_test_summary_near_the_end_is_not_the_runner(summary):
    """#1986 review: pytest's summary is in the last lines too, and repeats what a failing test printed."""
    end = "\n=========== 1 failed in 3.2s ===========\nError: Process completed with exit code 1.\n"
    tail = "step\n" * 10 + summary + end
    assert jf.classify(tail) == "real"


def test_out_of_turns_beats_docker():
    assert jf.classify("Cannot connect to the Docker daemon\nresult: error_max_turns\n") == "real"


@pytest.mark.parametrize("line", ["docker build failed: exit code 1", "the docker image test failed"])
def test_a_failing_docker_step_is_still_real(line):
    assert jf.classify(line) == "real"


def test_out_of_turns_wins_over_a_timeout_line():
    assert jf.classify("context deadline exceeded\nresult: error_max_turns\n") == "real"


def test_an_unreadable_log_is_real():
    assert jf.classify(None) == "real" and jf.classify("") == "real"


def test_read_tail_keeps_only_the_end_of_a_plain_log(tmp_path):
    (tmp_path / "log.txt").write_bytes(b"x" * 100_000 + b"context deadline exceeded")
    tail = jf.read_tail("log.txt", str(tmp_path))
    assert len(tail) == jf.TAIL_BYTES and tail.endswith("context deadline exceeded")


def test_read_tail_reaches_the_end_of_a_log_bigger_than_the_old_cap(tmp_path):
    with open(tmp_path / "big.txt", "wb") as f:
        f.seek(40 * 1024 * 1024)  # sparse: 40 MB of zeros first
        f.write(b"\ncontext deadline exceeded\n")
    assert jf.classify(jf.read_tail("big.txt", str(tmp_path))) == "timeout"


def test_a_zst_log_longer_than_the_read_cap_is_none(tmp_path, monkeypatch):
    (tmp_path / "long.log.zst").write_bytes(b"x")

    class Endless:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self, n): return b"y" * n

    monkeypatch.setattr(jf, "_opener", lambda path: Endless())
    monkeypatch.setattr(jf, "MAX_READ", 1024 * 1024)
    assert jf.read_tail("long.log", str(tmp_path)) is None


def test_read_tail_cannot_leave_the_log_folder(tmp_path):
    (tmp_path / "logs").mkdir()
    (tmp_path / "secret.txt").write_text("context deadline exceeded")
    assert jf.read_tail("../secret.txt", str(tmp_path / "logs")) is None
    assert jf.read_tail("", str(tmp_path)) is None and jf.read_tail("missing", str(tmp_path)) is None


def test_a_zstd_log_that_cannot_be_decoded_is_none(tmp_path):
    (tmp_path / "bad.log.zst").write_bytes(b"not zstd at all")
    assert jf.read_tail("bad.log", str(tmp_path)) is None


def test_backoff_is_2_4_8_minutes_and_three_retries_at_most():
    assert not jf.retry_due(1000, 0, 1000 + 119) and jf.retry_due(1000, 0, 1000 + 120)
    assert not jf.retry_due(1000, 1, 1000 + 239) and jf.retry_due(1000, 1, 1000 + 240)
    assert not jf.retry_due(1000, 2, 1000 + 479) and jf.retry_due(1000, 2, 1000 + 480)
    assert not jf.retry_due(0, jf.MAX_RETRIES, 10**9)

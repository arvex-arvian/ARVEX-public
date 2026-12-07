"""#1987: the read-only report before shrinking Docker's disk, and the office-only clean-up list. Fake docker and
wsl output only: nothing is removed, no Docker is asked."""

import json
import subprocess
import sys
from pathlib import Path

OFFICE = Path(__file__).resolve().parents[1] / "scripts" / "office-pc"
sys.path.insert(0, str(OFFICE))
import docker_disk_report as ddr  # noqa: E402

RUNNER = "docker.gitea.com/runner-images"
# `docker ps` shows the name a container was started from, as real Docker does, not the image ID.
JOB = "GITEA-ACTIONS-TASK-"
PS = [{"ID": "c1", "Names": f"{JOB}101_WORKFLOW-CI", "State": "exited", "Image": f"{RUNNER}:ubuntu-20.04"},
      {"ID": "c2", "Names": f"{JOB}102_WORKFLOW-CI", "State": "running", "Image": f"{RUNNER}:ubuntu-latest"},
      {"ID": "c3", "Names": "jv-postgres", "State": "exited", "Image": "jvstudio/api"},
      {"ID": "c4", "Names": f"{JOB}103-jv", "State": "exited", "Image": f"{RUNNER}:ubuntu-22.04"},
      {"ID": "c5", "Names": "act_runner", "State": "running", "Image": "gitea/act_runner"}]
IMAGES = [{"ID": "i-old", "Repository": RUNNER, "Tag": "ubuntu-22.04"},
          {"ID": "i-old", "Repository": "catthehacker/ubuntu", "Tag": "act-22.04"},  # same image, second tag
          {"ID": "i-live", "Repository": RUNNER, "Tag": "ubuntu-latest"},
          {"ID": "i-gone", "Repository": RUNNER, "Tag": "ubuntu-20.04"},  # only a stopped job container used it
          {"ID": "i-runner", "Repository": "gitea/act_runner", "Tag": "latest"},  # used by bare name
          {"ID": "i-unused", "Repository": "gitea/act_runner", "Tag": "0.2"},
          {"ID": "i-two", "Repository": "catthehacker/ubuntu", "Tag": "act-20.04"},
          {"ID": "i-two", "Repository": "catthehacker/ubuntu", "Tag": "act-old"},
          {"ID": "i-jv", "Repository": "jvstudio/api", "Tag": "latest"},
          {"ID": "i-mine", "Repository": "python", "Tag": "3.12"}]
WSL = ("  NAME                   STATE           VERSION\n* docker-desktop         Running         2\n"
       "  docker-desktop-data    Uninstalling    2\n")


def fake_run(args, down=()):
    if args[0] in down:
        return ddr.Ran(False, "", f"{args[0]} is down")
    if args[:2] == ["docker", "ps"]:
        return ddr.Ran(True, "\n".join(json.dumps(r) for r in PS) + "\nnot json\n")
    if args[:2] == ["docker", "images"]:
        return ddr.Ran(True, "\n".join(json.dumps(r) for r in IMAGES))
    if args[:2] == ["wsl", "-l"]:
        return ddr.Ran(True, WSL)
    raise AssertionError(f"unexpected command {args}")


def _report(tmp_path, run=fake_run):
    vhdx = tmp_path / "docker_data.vhdx"
    vhdx.write_bytes(b"x")
    return ddr.report(run, vhdx, file_bytes=lambda p: 95 * 10**9, used_bytes=lambda: 57 * 10**9)


def test_workrepo_is_never_the_offices():
    for name in ("jv-postgres", "/jv_api", "jvstudio/api:latest", "my/workrepo-web", "GITEA-ACTIONS-TASK-1:jv",
                 "GITEA-ACTIONS-TASK-103-jv"):
        assert ddr.protected(name), name
    for name in ("GITEA-ACTIONS-TASK-101", "docker.gitea.com/runner-images", "python"):
        assert not ddr.protected(name), name


def test_the_report_lists_only_stopped_job_containers_and_unused_runner_images(tmp_path):
    lines, containers, images = _report(tmp_path)
    assert [c["ID"] for c in containers] == ["c1"]  # not the running one, not workrepo's
    # i-live: a running job uses it by name; i-old: the kept c4 uses one of its two tags; i-runner: used as a bare
    # name (= :latest). i-gone was used only by c1, which is itself on the list.
    assert [(i["ID"], i["Tag"]) for i in images] == [("i-gone", "ubuntu-20.04"), ("i-unused", "0.2"),
                                                     ("i-two", "act-20.04"), ("i-two", "act-old")]
    text = "\n".join(lines)
    assert "takes 95.0 GB on C:" in text and "uses 57.0 GB" in text and "about 38 GB could come back" in text
    assert "docker-desktop-data (Uninstalling)" in text and "workrepo and volumes are never touched" in text
    assert "1 stopped job container(s), 3 unused runner image(s) (4 tag(s))" in text


def test_docker_down_reads_as_not_read_and_lists_nothing(tmp_path):
    lines, containers, images = _report(tmp_path, lambda a: fake_run(a, down=("docker",)))
    assert containers == [] and images == []
    text = "\n".join(lines)
    assert "Office leftovers: not read (docker is down)" in text and "May remove" not in text
    assert "docker-desktop-data (Uninstalling)" in text  # wsl was still read


def test_wsl_failing_reads_as_not_read_not_none(tmp_path):
    lines, _, images = _report(tmp_path, lambda a: fake_run(a, down=("wsl",)))
    text = "\n".join(lines)
    assert "WSL state: not read (wsl is down)" in text and "stuck: none" not in text
    assert images  # docker was still read


def test_clean_removes_exactly_the_listed_items_without_force():
    ran = []

    def run(cmd):
        ran.append(cmd)
        return ddr.Ran(True, "")

    images = [{"ID": "i-two", "Repository": "catthehacker/ubuntu", "Tag": "act-20.04"},
              {"ID": "i-dangling", "Repository": RUNNER, "Tag": "<none>"}]
    assert ddr.clean([{"ID": "c1"}], images, run=run) == (3, [])
    assert ran == [["docker", "rm", "c1"], ["docker", "rmi", "catthehacker/ubuntu:act-20.04"],
                   ["docker", "rmi", "i-dangling"]]
    assert not any("-f" in cmd or "prune" in cmd for cmd in ran)


def test_clean_counts_only_what_docker_removed_and_names_refusals():
    def run(cmd):
        if cmd[1] == "rmi":
            return ddr.Ran(False, "", "conflict: image is being used by running container c2")
        return ddr.Ran(True, "")

    removed, refused = ddr.clean([{"ID": "c1"}], [{"ID": "i-live", "Repository": RUNNER, "Tag": "ubuntu-latest"}],
                                 run=run)
    assert removed == 1
    assert refused == [f"{RUNNER}:ubuntu-latest (conflict: image is being used by running container c2)"]


def test_main_exits_1_when_docker_refuses(monkeypatch, capsys):
    monkeypatch.setattr(ddr, "report", lambda: ([], [{"ID": "c1"}], []))
    monkeypatch.setattr(ddr, "clean", lambda c, i: (0, ["c1 (no such container)"]))
    assert ddr.main(["--clean"]) == 1
    out = capsys.readouterr().out
    assert "Removed 0 office item(s)" in out and "refused c1 (no such container)" in out and "Next:" not in out


def _fake_subprocess(monkeypatch, result=None, error=None):
    def run(args, **kwargs):
        if error:
            raise error
        return result
    monkeypatch.setattr(ddr.subprocess, "run", run)


def test_run_decodes_wsl_utf16_bytes(monkeypatch):
    _fake_subprocess(monkeypatch, subprocess.CompletedProcess([], 0, WSL.encode("utf-16-le"), b""))
    r = ddr._run(["wsl", "-l", "-v"])
    assert r.ok and ddr.stuck_distros(r.out) == ["docker-desktop-data (Uninstalling)"]
    assert ddr.stuck_distros("  NAME STATE VERSION\n* Ubuntu Running 2\n") == []


def test_run_reports_nonzero_exit_timeout_and_missing_program(monkeypatch):
    _fake_subprocess(monkeypatch, subprocess.CompletedProcess([], 1, b"", b"error during connect: pipe not found\n"))
    assert ddr._run(["docker", "ps"]) == ddr.Ran(False, "", "error during connect: pipe not found")
    _fake_subprocess(monkeypatch, subprocess.CompletedProcess([], 3, b"", b""))
    assert ddr._run(["docker", "ps"]).why == "exit code 3"
    _fake_subprocess(monkeypatch, error=subprocess.TimeoutExpired(["wsl"], 60))
    assert ddr._run(["wsl", "-l", "-v"]) == ddr.Ran(False, "", "timed out after 60 s")
    _fake_subprocess(monkeypatch, error=FileNotFoundError(2, "No such file or directory"))
    assert ddr._run(["docker", "ps"]).why == "could not start docker: No such file or directory"

"""Before shrinking Docker's disk on DILSHAN (#1987): what the disk file really takes, what Docker uses, the stuck
WSL distro, and what the office alone may remove. Read only by default.

    python docker_disk_report.py             # the report; changes nothing
    python docker_disk_report.py --clean     # also removes the office's own leftovers listed under "may remove"

23 Nov: C: had 3.6 GB free; docker_data.vhdx was 95 GB while `docker system df` showed about 57 GB, and
docker-desktop-data was stuck "Uninstalling" since an update. The plan in #1987: check the disk file is sparse,
reclaim office-owned images and containers only, compact in a quiet window with shrink.py, then run the backup's
Drive copy again.

"Office-owned" is narrow on purpose: stopped job containers (`GITEA-ACTIONS-TASK-...`) and images of the runner
images (`docker.gitea.com/runner-images`, `gitea/act_runner`, `catthehacker`) that no container uses. Anything named
for workrepo (`jv...`, `workrepo`) is never listed and never touched, nor are volumes. `--clean` removes only
what the report listed, one `docker rm` / `docker rmi` each (never `-f`, never a prune of everything), and
says what Docker refused. A read that fails (Docker stopped, wsl.exe hanging) shows as "not read", never as "none".
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import disk_docker  # noqa: E402 - sits next to this file
import shrink  # noqa: E402 - sits next to this file; one place knows where the disk file is

OFFICE_IMAGES = ("docker.gitea.com/runner-images", "gitea/act_runner", "catthehacker/")
JOB_CONTAINER = "GITEA-ACTIONS-TASK-"
NEVER = ("jv", "workrepo")  # Dilshan's workrepo project: not the office's to clean
GB = 1e9


def protected(name: str) -> bool:
    """workrepo's: any part of the name (between / : . _ -) starting "jv", or "workrepo" anywhere."""
    low = name.lower()
    return "workrepo" in low or any(part.startswith("jv") for part in re.split(r"[/:._-]", low) if part)


def json_lines(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def office_containers(rows: list[dict]) -> list[dict]:
    """Stopped job containers, never a running one, never a protected one."""
    return [r for r in rows if str(r.get("Names", "")).startswith(JOB_CONTAINER)
            and str(r.get("State", "")).lower() in ("exited", "created", "dead") and not protected(str(r.get("Names")))]


def _names(row: dict) -> set[str]:
    """What `docker ps` may show as a container's Image for this `docker images` row: ID, repo:tag, bare repo."""
    repo, tag = str(row.get("Repository", "")), str(row.get("Tag", ""))
    names = {str(row.get("ID", "")), f"{repo}:{tag}"}
    if tag == "latest":
        names.add(repo)  # a bare name means :latest
    return names


def office_images(rows: list[dict], used: set[str]) -> list[dict]:
    """Runner image tags whose image no kept container uses (by name or ID), never a protected one.

    `docker ps` gives the name a container was started from, not the image ID, and `docker images` gives one row
    per tag: an image is in use when any of its tags (or its ID) is in `used`, and then none of its tags is listed.
    """
    used_ids = {str(r.get("ID", "")) for r in rows if _names(r) & used}
    return [r for r in rows if str(r.get("Repository", "")).startswith(OFFICE_IMAGES)
            and str(r.get("ID", "")) not in used_ids and not protected(str(r.get("Repository", "")))]


def stuck_distros(wsl_text: str) -> list[str]:
    """Distros `wsl -l -v` lists in a state other than Running or Stopped (e.g. Uninstalling)."""
    out = []
    for line in wsl_text.replace("\x00", "").splitlines()[1:]:
        parts = line.replace("*", " ").split()
        if len(parts) >= 3 and parts[-2] not in ("Running", "Stopped"):
            out.append(f"{parts[0]} ({parts[-2]})")
    return out


class Ran(NamedTuple):
    ok: bool
    out: str
    why: str = ""  # why it failed: Docker's own message, a timeout, a missing program


def _decode(raw: bytes | None) -> str:
    """wsl.exe writes UTF-16; docker writes UTF-8."""
    raw = raw or b""
    return raw.decode("utf-16-le", "replace") if raw[1:2] == b"\x00" else raw.decode("utf-8", "replace")


def _run(args: list[str]) -> Ran:
    try:
        r = subprocess.run(args, capture_output=True, timeout=60, creationflags=disk_docker.NO_WINDOW)
    except subprocess.TimeoutExpired:
        return Ran(False, "", "timed out after 60 s")
    except OSError as e:
        return Ran(False, "", f"could not start {args[0]}: {e.strerror or e}")
    out, err = _decode(r.stdout), _decode(r.stderr).strip()
    if r.returncode != 0:
        return Ran(False, out, (err.splitlines() or [f"exit code {r.returncode}"])[-1])
    return Ran(True, out)


def report(run=_run, vhdx: Path | None = None, file_bytes=disk_docker.docker_file,
           used_bytes=disk_docker.docker_bytes) -> tuple[list[str], list[dict], list[dict]]:
    """(lines, containers, images): the report and what the office may remove. A read that fails says so."""
    vhdx = vhdx or shrink.VHDX
    size = vhdx.stat().st_size if vhdx is not None and vhdx.exists() else None
    taken, used = file_bytes(vhdx), used_bytes()
    lines = [
        f"Disk file: {vhdx}",
        f"  size {size / GB:.1f} GB, takes {taken / GB:.1f} GB on C:" if size and taken else "  size: not read",
        f"Docker says it uses {used / GB:.1f} GB" if used else "Docker's own count: not read (is Docker running?)",
    ]
    if taken and used and taken > used * 1.3:
        lines.append(f"  about {(taken - used) / GB:.0f} GB could come back by compacting (shrink.py, a quiet window)")
    wsl = run(["wsl", "-l", "-v"])
    if wsl.ok:
        stuck = stuck_distros(wsl.out)
        lines.append("WSL distros stuck: " + (", ".join(stuck) if stuck else "none"))
    else:
        lines.append(f"WSL state: not read ({wsl.why})")
    ps = run(["docker", "ps", "-a", "--format", "{{json .}}"])
    imgs = run(["docker", "images", "--format", "{{json .}}"]) if ps.ok else ps
    if not imgs.ok:
        lines.append(f"Office leftovers: not read ({imgs.why}). Nothing is listed, so --clean removes nothing.")
        return lines, [], []
    all_ps = json_lines(ps.out)
    containers = office_containers(all_ps)
    images = office_images(json_lines(imgs.out), {str(r.get("Image", "")) for r in all_ps if r not in containers})
    image_ids = {str(i.get("ID", "")) for i in images}
    lines.append(f"May remove (office only): {len(containers)} stopped job container(s), {len(image_ids)} unused "
                 f"runner image(s) ({len(images)} tag(s)). workrepo and volumes are never touched.")
    return lines, containers, images


def _image_ref(row: dict) -> str:
    """repo:tag, so an image with two tags isn't refused for want of -f; the ID only for an untagged one."""
    tag = str(row.get("Tag", ""))
    return f"{row['Repository']}:{tag}" if tag and tag != "<none>" else str(row["ID"])


def clean(containers: list[dict], images: list[dict], run=_run) -> tuple[int, list[str]]:
    """Removes exactly the listed items, one at a time, without force. (how many Docker removed, what it refused)."""
    removed, refused = 0, []
    cmds = [["docker", "rm", str(c["ID"])] for c in containers] + [["docker", "rmi", _image_ref(i)] for i in images]
    for cmd in cmds:
        r = run(cmd)
        if r.ok:
            removed += 1
        else:
            refused.append(f"{cmd[-1]} ({r.why})")
    return removed, refused


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--clean", action="store_true", help="remove the office-only items the report lists")
    args = parser.parse_args(argv)
    lines, containers, images = report()
    print("\n".join(lines))
    if args.clean:
        removed, refused = clean(containers, images)
        print(f"Removed {removed} office item(s).")
        for item in refused:
            print(f"  Docker refused {item}")
        if refused:
            print("Not everything came off: look at the refusals before shrink.py.")
            return 1
        print("Next: shrink.py in a quiet window.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

"""Did every office piece come back after the reboot? (#1519)  Read-only: it never starts, stops or fixes anything.

    python boot_check.py --laptop office|private [--state <ARVEX data folder>]

Prints one `PASS <piece>` or `FAIL <piece> <reason>` line per piece of `boot_pieces.PIECES` on that laptop, then
`N/M pass`, and exits 0 only when every piece passes. Run it from an administrator terminal: the runners are SYSTEM
tasks, which a normal one can't see, so without it they are `FAIL ... unknown`, never PASS. With `--state` it also
writes `office_bootcheck.json` there (piece keys only) for "ARVEX, did the office come back?".

Every read is a fixed local PowerShell, file or 127.0.0.1 read with a timeout; names come from boot_pieces.py only.
Nothing it prints holds a command line, an environment value or log text.
"""
from __future__ import annotations

import argparse
import pathlib
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import boot_rules  # noqa: E402 - sits next to this file in C:\gitea\office-tools
import state_file  # noqa: E402
from boot_pieces import (  # noqa: E402
    DOCKER,
    FILE_FRESH,
    HTTP,
    LAPTOPS,
    PROCESS,
    PROCESSES,
    SERVICE,
    TASK_RAN,
    TASK_RUNNING,
    Piece,
    pieces_for,
)

STATE_FILE = "office_bootcheck.json"
PS_TIMEOUT = 10  # seconds per PowerShell read; just after a boot PowerShell itself can take a few to start
HTTP_TIMEOUT = 5
DOCKER_TIMEOUT = 10
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_TIME = "yyyy-MM-dd HH:mm:ss"  # UTC; Python 3.10 can't parse PowerShell's 'o' format (7 digits, Z)
_BOOT = f"(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToUniversalTime().ToString('{_TIME}')"
_SERVICE = "$s = Get-Service -Name 'NAME' -ErrorAction SilentlyContinue; if ($s) { $s.Status.ToString() } else { 'missing' }"
_TASK = ("$t = Get-ScheduledTask -TaskName 'NAME' -ErrorAction SilentlyContinue | Select-Object -First 1; "
         "if (-not $t) { 'missing'; exit 0 }; $i = $t | Get-ScheduledTaskInfo -ErrorAction Stop; $r = $i.LastRunTime; "
         f"$at = if ($r -and $r.Year -gt 2000) {{ $r.ToUniversalTime().ToString('{_TIME}') }} else {{ '' }}; "
         "'{0}|{1}|{2}' -f $t.State, $at, $i.LastTaskResult")
_RUNNER = ("(Get-CimInstance Win32_Process -Filter \"Name like '%act_runner%' or Name like '%gitea-runner%'\" "
           "| Where-Object { $_.CommandLine -like '*NAME*' } | Measure-Object).Count")
_CLAUDE = ("(Get-Process claude -ErrorAction SilentlyContinue | "  # as claude_app_guard.py counts it
           "Where-Object { $_.Path -like '*WindowsApps\\Claude_*' } | Measure-Object).Count")


def _time(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


class Windows:
    """The real reads. Tests pass a fake with the same methods, so none of these run there."""

    def ps(self, script: str) -> str | None:
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True,
                               timeout=PS_TIMEOUT, creationflags=NO_WINDOW)
        except (subprocess.TimeoutExpired, OSError):
            return None
        return r.stdout.strip() if r.returncode == 0 else None

    def elevated(self) -> bool:
        try:
            import ctypes
            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except (AttributeError, OSError):
            return False

    def boot_at(self) -> datetime | None:
        try:
            return _time(self.ps(_BOOT) or "")
        except ValueError:
            return None

    def read(self, kind: str, target: str) -> object:
        """What one probe saw: see boot_rules.Seen. None when it couldn't be read."""
        if kind == SERVICE:
            return self.ps(_SERVICE.replace("NAME", target)) or None
        if kind in (TASK_RUNNING, TASK_RAN):
            return self._task(self.ps(_TASK.replace("NAME", target)))
        if kind == PROCESS:
            script = _CLAUDE if PROCESSES.get(target) == "claude" else _RUNNER.replace("NAME", target)
            out = self.ps(script)
            return int(out) > 0 if out and out.isdigit() else None
        if kind == HTTP:
            return self._http(target)
        if kind == FILE_FRESH:
            try:
                return datetime.fromtimestamp(pathlib.Path(target).stat().st_mtime, timezone.utc)
            except FileNotFoundError:
                return boot_rules.MISSING
            except OSError:
                return None
        if kind == DOCKER:
            return self._docker()
        return None

    def _task(self, out: str | None) -> object:
        if out == boot_rules.MISSING:
            return out
        try:
            state, at, result = (out or "").split("|")
            return boot_rules.TaskSeen(state, _time(at) if at else None, int(result))
        except ValueError:
            return None

    def _http(self, url: str) -> object:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 127.0.0.1 only, never a proxy
        try:
            with opener.open(url, timeout=HTTP_TIMEOUT) as r:
                return r.status
        except urllib.error.HTTPError as e:
            return e.code
        except (urllib.error.URLError, OSError, ValueError):
            return False

    def _docker(self) -> object:
        try:
            r = subprocess.run(["docker", "info", "--format", "{{.ServerVersion}}"], capture_output=True, text=True,
                               timeout=DOCKER_TIMEOUT, creationflags=NO_WINDOW)
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return False
        except OSError:
            return None
        return r.returncode == 0


def check(pieces: list[Piece], reader, now: datetime) -> tuple[datetime | None, list[tuple[Piece, object]], bool]:
    """(boot time, (piece, verdict) per piece, elevated). Probes of an admin piece aren't read without elevation."""
    boot_at = reader.boot_at()
    elevated = reader.elevated()
    out = []
    for piece in pieces:
        if boot_at is None or (piece.admin and not elevated):
            out.append((piece, boot_rules.Verdict(None, boot_rules.UNKNOWN)))
            continue
        seen = {probe: reader.read(*probe) for probe in piece.probes}
        out.append((piece, boot_rules.judge(piece, seen, boot_at, now)))
    return boot_at, out, elevated


def main(argv: list[str] | None = None, reader=None, now: datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description="Read-only PASS/FAIL per office piece after a reboot (#1519).")
    parser.add_argument("--laptop", required=True, choices=LAPTOPS)
    parser.add_argument("--state", type=pathlib.Path, help="ARVEX's data folder, for the spoken answer")
    args = parser.parse_args(argv)
    now = now or datetime.now(timezone.utc)
    boot_at, verdicts, elevated = check(pieces_for(args.laptop), reader or Windows(), now)
    if boot_at is None:
        print("NOTE boot time unknown: every piece is unknown")
    else:
        print(f"booted {boot_at:%Y-%m-%d %H:%M} UTC, {int((now - boot_at).total_seconds() // 60)} min ago")
    if not elevated:
        print("NOTE not run as administrator: the runners are unknown")
    for piece, verdict in verdicts:
        print(boot_rules.line(piece, verdict))
    failing = [piece.key for piece, verdict in verdicts if verdict.ok is not True]
    print(f"{len(verdicts) - len(failing)}/{len(verdicts)} pass")
    if args.state is not None and boot_at is not None:
        # The sign-in task runs without administrator rights (#1882): the runners it can't see are "unchecked",
        # said as such, not "not back".
        unchecked = [piece.key for piece, _ in verdicts if piece.admin and not elevated]
        state = {"boot_at": boot_at.isoformat(), "checked_at": now.isoformat(), "laptop": args.laptop,
                 "total": len(verdicts) - len(unchecked), "failing": [k for k in failing if k not in unchecked],
                 "unchecked": unchecked}
        if not state_file.save(args.state / STATE_FILE, state):
            print("NOTE could not save the result for ARVEX")
    return 0 if not failing else 1


if __name__ == "__main__":
    sys.exit(main())

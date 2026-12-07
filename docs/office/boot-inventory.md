# Office boot inventory (#1519)

Every office piece that must come back by itself after a reboot or a Windows update, on both laptops. The same list
is data in `scripts/office-pc/boot_pieces.py`; `tests/test_office_pc_boot_rules.py` fails when a piece there has no
row here. "office" is DILSHAN (runs Gitea), "private" is PRIVATE.

| Piece (check key) | Laptop | How it starts | Owner | What the check tests (PASS) |
| --- | --- | --- | --- | --- |
| `runner:DILSHAN-2` | office | Task `ARVEX runner 2`, SYSTEM, at startup + 2 min, restart 3 times 1 min apart | devops-engineer | The task is Running and an `act_runner` process has `runner2` in its command line |
| `runner:DILSHAN-3` | office | Task `ARVEX runner 3`, as above | devops-engineer | As above, marker `runner3` |
| `gitea` | office | Service `gitea`, delayed automatic, restarts on failure (`sc failure`) | devops-engineer | The service is Running and `http://127.0.0.1:3000/api/healthz` answers 200 |
| `docker` | office | Docker Desktop's "Start Docker Desktop when you sign in" | devops-engineer | `docker info` answers within 10 s |
| `delivery-lead` | office | Task `ARVEX delivery lead`, every 10 min, as Dilshan, plus a run at sign-in | Delivery Lead (#1477) | It started after the boot and its last run didn't fail (0, or still running) |
| `hq-refresh` | office | Task `ARVEX HQ refresh`, every 10 min, plus a run at sign-in | engineering-manager | As the Delivery Lead, and `C:\gitea\www\office\data.json` was written after the boot, under 20 min ago |
| `watch-feed` | office | Task `ARVEX bug watch feed`, plus a run at sign-in | devops-engineer | It started after the boot without failing, and `C:\gitea\www\office\bugs\events.json` was written after the boot, under 5 min ago |
| `office-alarm` | office | Task `ARVEX office alarm` (`scripts/install-office-alarm.ps1`), every 5 min, plus a run at sign-in | reliability-engineer | It started after the boot without failing. It restarts a dead runner or feed, so it must be back first |
| `merge-queue` | office | Task `ARVEX merge queue` (`scripts/install-merge-queue.ps1`), every 5 min, plus a run at sign-in | delivery-lead | As the Delivery Lead. Disabled on purpose (`Disable-ScheduledTask`) shows as `FAIL merge-queue not run since boot` |
| `claude-app` | office, private | A shortcut in the Startup folder (`ARVEX Claude app.lnk`) or the app's own "launch at login" | reliability-engineer | A `claude` process from the Windows Apps folder is running (as `claude_app_guard.py` counts it) |
| `rc-keepwarm` | office, private | Task `ARVEX RC keep-warm` (`scripts/install-rc-keepwarm.ps1`), every minute, plus a run at sign-in | reliability-engineer | It started after the boot without failing. Not installed on a laptop: `PASS rc-keepwarm (not installed)` |
| `rc-session` | office, private | Task `ARVEX RC session`, started by `ARVEX RC keep-warm` every minute (`scripts/install-rc-keepwarm.ps1`) | reliability-engineer | The task is Running. Not installed on a laptop: `PASS rc-session (not installed)` |
| `runner:PRIVATE` | private | Task `ARVEX runner` (`scripts/gitea/join-runner.ps1`), SYSTEM, at startup + 2 min, restart 3 times 1 min apart | devops-engineer | The task is Running and an `act_runner` process has `gitea-runner` in its command line |
| `docker` | private | Docker Desktop's "Start Docker Desktop when you sign in" | devops-engineer | `docker info` answers within 10 s |
| `office-alarm` | private | Task `ARVEX office alarm (outside)` (`install-office-alarm.ps1 -Outside`), every 5 min, plus a run at sign-in | reliability-engineer | It started after the boot without failing |
| `heartbeat-watch` | private | Task `ARVEX heartbeat watch` (`heartbeat.py watch`, see `scripts/office-pc/README.md`), every 10 min, plus a run at sign-in | reliability-engineer | It started after the boot without failing |

Left out on purpose, so a check that passes says nothing about them:

| Process | Why it is not a piece |
| --- | --- |
| Merge helper (`ARVEX merge helper`, `auto_merge2.py`) | Stopped while the merge queue runs; checking it would fail every reboot. The alarm's `helper_down` covers it when it is used |
| Merge watch (`ARVEX merge watch`) | Off on purpose since 9 Nov; it must not come back |
| Ask reminder (`ARVEX ask reminder`) | Hourly: its first run can come 60 min after sign-in, after the check. The heartbeat watch notices it |
| Nightly backup (SYSTEM, 2am) | Runs at night, not at boot; its own push and the "Backup failed jobs" self-check notice a missed night |
| Fresh rounds, battery guard, disk watch, milestone guard | Run inside each Delivery Lead round, so `delivery-lead` covers them |

The task names must match `Get-ScheduledTask` on that laptop exactly. A name that doesn't match shows as
`FAIL <piece> missing`, never as PASS. The repo names no task for the HQ refresh or the heartbeat watch, so
`ARVEX HQ refresh` and `ARVEX heartbeat watch` are picked here: if either has another name, change it in
`boot_pieces.py`, here, and in `install-boot.ps1` in one PR.

## Setting it up (Dilshan, once per laptop, as administrator)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\office-pc\install-boot.ps1
```

It prints `ok:` for a piece already set, `changed:` for one it set, and `MANUAL:` for one it can't set (Docker's
own sign-in setting, or a task Windows won't change, such as one saved with a password: add its "At log on" trigger
in Task Scheduler). Before its first change to a piece it saves that piece's old settings in
`data\boot-setup-before.json` (git-ignored), so it is safe to run twice, and `-Undo` puts the saved settings back,
only for the tasks named here. It never takes, prints or writes a token. It also registers
`ARVEX boot check`: 10 minutes after sign-in it runs the check below with `--state`, so ARVEX can answer
"did the office come back?". That task is not elevated (it runs from this user-writable folder), so it can't see the
runners: it leaves them unchecked and says so. Run the check by hand as administrator to include them.

**Sign-in.** Docker Desktop and the Claude app need Dilshan signed in, so the 10 minutes count from his sign-in, not
from the power button (option (a) in the design on #1519). Auto-logon is not used: it keeps the password on disk.

## The check

From an administrator terminal in the ARVEX folder, after a reboot (Dilshan picks the time; nobody reboots a laptop
remotely):

```powershell
.venv\Scripts\python scripts\office-pc\boot_check.py --laptop office --state data
```

(`--laptop private` on PRIVATE.) One `PASS <piece>` or `FAIL <piece> <reason>` line per piece, then `N/M pass`; the
exit code is 0 only when every piece passes. Reasons are fixed words: `not running`, `not run since boot`,
`last run failed`, `stale`, `missing`, `no answer` and `unknown`. A piece it can't read is `FAIL ... unknown`, never
PASS; without administrator rights the runners are unknown. It is read-only: it starts, stops and fixes nothing (the
office alarm and the watchdogs do that). Done when both laptops print all PASS within 10 minutes of sign-in.

Then: "ARVEX, did the office come back?" answers for this laptop only: "All 12 office parts on this PC are back.", or
"Two parts on this PC are not back: runner DILSHAN-3 and Docker.", or "I haven't checked since the restart yet." when
no check has run since the boot. After the sign-in check it adds "I can't see the runners without administrator
rights."

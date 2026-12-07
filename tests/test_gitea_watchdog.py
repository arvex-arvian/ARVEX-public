"""#1692: Gitea comes back on its own after a backup that died. The scripts are PowerShell (no PowerShell in CI), so
these read them, like the #1455 tests in test_backup_private.py: order, rights and the one action the watchdog has."""

import re
from pathlib import Path

import pytest

GITEA = Path(__file__).resolve().parent.parent / "scripts" / "gitea"
STEPS = ["waiting for jobs", "runners held", "gitea stopped", "dump started", "dump done", "gitea started",
         "bundles", "encrypt", "drive"]


def read(name: str) -> str:
    return (GITEA / name).read_text(encoding="utf-8")


def code(name: str) -> list[str]:
    return [line.strip() for line in read(name).splitlines() if line.strip() and not line.lstrip().startswith("#")]


def at(lines: list[str], text: str) -> int:
    return next(i for i, line in enumerate(lines) if text in line)


@pytest.mark.parametrize("name", sorted(p.name for p in GITEA.glob("*.ps1")))
def test_every_gitea_script_stays_under_200_lines(name):
    assert len(read(name).splitlines()) < 200


def test_each_backup_step_is_appended_to_the_log_as_it_happens():
    steps = read("backup-steps.ps1")
    assert "Add-Content -Encoding UTF8 -Path $LogFile" in steps  # per line, not the buffered transcript
    assert '$LogFile = "$Root\\log\\backup-$Day.log"' in steps
    lines = code("backup.ps1")
    assert at(lines, '. "$PSScriptRoot\\backup-steps.ps1"') < at(lines, 'Say "')  # Say exists before its first use
    assert "backup-$Day.transcript.log" in read("backup.ps1")  # never the same file Say appends to
    said = [line if 'Say "' in line else "" for line in lines]
    found = [next(i for i, line in enumerate(said) if step in line) for step in STEPS]
    assert found == sorted(found), dict(zip(STEPS, found, strict=True))


def test_the_lock_is_taken_before_gitea_stops_and_dropped_last_in_the_finally():
    lines = code("backup.ps1")
    first_lock = at(lines, "Lock-Backup")
    assert first_lock < at(lines, "Stop-Service gitea")
    dump = at(lines, 'gitea.exe" dump')
    assert max(i for i, line in enumerate(lines[:dump]) if line.startswith("Lock-Backup")) > at(lines, "Stop-Service")
    finally_at, bundles = at(lines, "} finally {"), at(lines, 'Say "bundles"')
    body = lines[finally_at:bundles]
    assert body[-2].startswith("Unlock-Backup") and body[-1] == "}"  # after Gitea and the runners were started
    steps = read("backup-steps.ps1")
    assert "pid = $PID; pid_start = $me.StartTime" in steps and "start = (Stamp)" in steps


def test_the_watchdog_leaves_a_running_gitea_and_a_live_backup_alone():
    lines = code("gitea-watchdog.ps1")
    start = at(lines, "Start-Service gitea")
    assert at(lines, 'if ($svc.Status -eq "Running")') < at(lines, "$owner = Get-BackupOwner") < start
    assert at(lines, "if ($owner) { exit 0 }") < start
    owner = read("gitea-watchdog.ps1")
    assert "$LockMaxAge = New-TimeSpan -Minutes 60" in owner and "$age -ge $LockMaxAge" in owner
    assert "Get-Process -Id ([int]$lock.pid)" in owner and "$proc.StartTime.ToUniversalTime() - $lockPidStart" in owner
    assert "if (-not $proc -or -not $lockPidStart) { return \"\" }" in owner  # a dead pid or a bad lock is no owner


def test_the_watchdog_only_ever_starts_the_gitea_service():
    script = "\n".join(code("gitea-watchdog.ps1"))
    assert re.findall(r"\b(?:Start|Stop|Restart|Set|New|Remove)-(?:Service|ScheduledTask)\b[^\n]*", script) == [
        "Start-Service gitea -ErrorAction Stop"]
    assert "Invoke-Expression" not in script and "& " not in script.replace("-band", "")
    dots = re.findall(r'^\s*(?:try \{ )?\. "([^"]+)"', script, re.M)
    assert sorted(dots) == ["$PSScriptRoot\\backup-push.ps1", "$PSScriptRoot\\backup-steps.ps1"]


def test_the_watchdog_pushes_once_per_outage_with_the_error_type_only():
    script = read("gitea-watchdog.ps1")
    push = script[script.index("function Send-OutagePush"):]
    assert push.index("if (Test-Path $OutageFile) { return }") < push.index("Set-Content") < push.index("Send-Push")
    assert 'Send-OutagePush "Gitea was down, restarted"' in script
    assert 'Send-OutagePush "Gitea is down and would not start ($failed)"' in script
    assert "$failed = $_.Exception.GetType().Name" in script and "Exception.Message" not in script
    running = script[script.index('if ($svc.Status -eq "Running")'):]
    assert running.index("Remove-Item $OutageFile") < running.index("exit 0")  # back up: the next outage pushes
    assert "Wait-GiteaHealthy" in script and "watchdog-$Day.log" in script


def test_the_push_keeps_one_topic_path_and_never_prints_it():
    push = read("backup-push.ps1")
    assert "function Send-Push($Title, $Msg)" in push
    assert 'Send-Push "ARVEX backup failed"' in push  # the backup's failure push still reads the same way
    assert "Write-Host $topic" not in push and "$topic\"" not in push.replace("ntfy.sh/$topic\"", "")


def test_setup_checks_the_rights_and_registers_both_tasks_safely_again():
    lines = code("install-as-admin.ps1")
    acl = at(lines, "(Get-Acl $f).Access")
    assert acl < at(lines, 'Register-ScheduledTask -TaskName "ARVEX Gitea backup"')
    watchdog = lines[at(lines, 'Register-ScheduledTask -TaskName "ARVEX Gitea watchdog"')]
    assert '-User "SYSTEM"' in watchdog and "-Force" in watchdog
    script = read("install-as-admin.ps1")
    assert "-RepetitionInterval (New-TimeSpan -Minutes 5)" in script
    assert "-MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5)" in script
    assert '"S-1-1-0", "S-1-5-11", "S-1-5-32-545"' in script  # Everyone, Authenticated Users, Users
    backup = lines[at(lines, "$bset = New-ScheduledTaskSettingsSet")]
    assert "-DontStopIfGoingOnBatteries" in backup  # the likely 18 Nov kill: the laptop went on battery


@pytest.mark.parametrize("name", ["install-gitea.ps1", "backup-setup.ps1", "install-as-admin.ps1"])
def test_every_copy_step_brings_the_new_scripts(name):
    script = read(name)
    assert "backup-steps.ps1" in script and "gitea-watchdog.ps1" in script


def test_restore_refuses_while_the_watchdog_is_enabled_even_with_gitea_stopped():
    text = read("restore.ps1")
    guard = next(line for line in text.splitlines() if "if ($replaceGitea -and (" in line)
    assert '$wd.State -ne "Disabled"' in guard and "throw" in guard and "Disable-ScheduledTask" in guard
    lines = code("restore.ps1")
    assert at(lines, "Get-ScheduledTask 'ARVEX Gitea watchdog'") < at(lines, 'Move-Item "$GRoot\\$d"')


def test_the_watchdog_removes_only_the_lock_it_judged_dead():
    lines = code("gitea-watchdog.ps1")
    saved, start, removed = at(lines, "$deadLock ="), at(lines, "Start-Service gitea"), at(lines, "if ($deadLock")
    assert saved < start < removed
    assert "-eq $deadLock" in lines[removed]  # a backup that wrote a fresh lock meanwhile keeps it

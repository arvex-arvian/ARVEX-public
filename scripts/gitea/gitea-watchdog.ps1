# ARVEX Gitea watchdog (#1692). Runs as SYSTEM every 5 minutes (task "ARVEX Gitea watchdog", registered by
# install-as-admin.ps1). Its one action is Start-Service gitea, when the service is not running and no live backup
# owns it. On 18 Nov the 2am backup was killed with Gitea stopped and the office stood still until Dilshan was there
# to give an admin Yes: a killed backup never reaches its finally, so something outside it has to bring Gitea back.
# A backup owns Gitea while backup.lock names a live process (same pid and start time) and is under an hour old.
# One push per outage; a line in C:\gitea\log\watchdog-<day>.log only when it acted or failed. No secrets here.
$ErrorActionPreference = "Continue"
$Root = "C:\gitea"
$Day  = Get-Date -Format yyyy-MM-dd
$LogFile = "$Root\log\watchdog-$Day.log"
. "$PSScriptRoot\backup-steps.ps1"  # $LockFile, Stamp, Say (to $LogFile), Wait-GiteaHealthy
$OutageFile = "$Root\backups\watchdog-outage.json"  # there while an outage was pushed: one push per outage
$LockMaxAge = New-TimeSpan -Minutes 60  # the backup takes about 40; older is a hung or dead one

function Get-UtcTime($text) {
  try { return [datetime]::Parse($text, [Globalization.CultureInfo]::InvariantCulture,
    [Globalization.DateTimeStyles]::AdjustToUniversal -bor [Globalization.DateTimeStyles]::AssumeUniversal) } catch { return $null }
}

# Why a live backup owns Gitea now, or "" when none does (no lock, a dead pid, a reused pid, or over an hour old).
function Get-BackupOwner {
  if (-not (Test-Path $LockFile)) { return "" }
  $item = Get-Item $LockFile -ErrorAction SilentlyContinue
  try { $lock = Get-Content -Raw $LockFile -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop }
  catch {
    # Unreadable: kept only while it is young (by its file time), so a broken lock can't hold Gitea down for good.
    if ($item -and ((Get-Date).ToUniversalTime() - $item.LastWriteTimeUtc) -lt $LockMaxAge) { return "unreadable lock under an hour old" }
    return ""
  }
  $start = Get-UtcTime "$($lock.start)"
  $age = if ($start) { (Get-Date).ToUniversalTime() - $start } else { $null }
  if ($null -eq $age -or $age -lt [TimeSpan]::Zero -or $age -ge $LockMaxAge) { return "" }
  $proc = Get-Process -Id ([int]$lock.pid) -ErrorAction SilentlyContinue
  $lockPidStart = Get-UtcTime "$($lock.pid_start)"
  if (-not $proc -or -not $lockPidStart) { return "" }
  try { $gap = [math]::Abs(($proc.StartTime.ToUniversalTime() - $lockPidStart).TotalSeconds) } catch { return "" }
  if ($gap -ge 1) { return "" }  # the pid was reused by another process (the lock keeps whole seconds)
  return "backup pid $($lock.pid) since $($lock.start)"
}

# One push per outage: the file is written before the send, so a send that hangs or fails is not repeated.
function Send-OutagePush($Msg) {
  if (Test-Path $OutageFile) { return }
  try { @{ since = (Stamp); msg = $Msg } | ConvertTo-Json -Compress | Set-Content -Encoding ASCII $OutageFile -ErrorAction Stop }
  catch { Say "WARNING outage file not written ($($_.Exception.GetType().Name)): a later run may push again" }
  try { . "$PSScriptRoot\backup-push.ps1"; Send-Push "ARVEX Gitea" $Msg; Say "push sent: $Msg" }
  catch { Say "PROBLEM: could not send the push ($($_.Exception.GetType().Name))" }
}

$svc = Get-Service gitea -ErrorAction SilentlyContinue
if (-not $svc) {
  Say "PROBLEM: no gitea service"
  Send-OutagePush "Gitea is down and would not start (no gitea service)"
  exit 1
}
if ($svc.Status -eq "Running") {
  Remove-Item $OutageFile -ErrorAction SilentlyContinue  # back up: the next outage gets its own push
  exit 0
}
$owner = Get-BackupOwner
if ($owner) { exit 0 }  # the backup stopped it on purpose and is still alive: its finally starts Gitea

Say "gitea is $($svc.Status) and no live backup owns it: starting it"
$deadLock = if (Test-Path $LockFile) { Get-Content -Raw $LockFile -ErrorAction SilentlyContinue } else { $null }  # the lock judged dead
$failed = ""
try {
  Start-Service gitea -ErrorAction Stop
  if (-not (Wait-GiteaHealthy)) { $failed = "NoAnswer" }
} catch { $failed = $_.Exception.GetType().Name }
if ($failed) {
  Say "PROBLEM: gitea did not start ($failed)"
  Send-OutagePush "Gitea is down and would not start ($failed)"
  exit 1
}
Say "gitea started (healthy)"
# Only the lock judged dead above: a backup that started meanwhile has written its own, which stays.
if ($deadLock -and ((Get-Content -Raw $LockFile -ErrorAction SilentlyContinue) -eq $deadLock)) { Remove-Item $LockFile -ErrorAction SilentlyContinue; Say "stale backup.lock removed" }
Send-OutagePush "Gitea was down, restarted"
exit 0

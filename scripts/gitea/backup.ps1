# Nightly ARVEX backup: a full Gitea dump plus a git bundle of every repo, and (#1030) ARVEX's .env and data\,
# C:\gitea\secrets, the office tools and the Claude Code memory, all encrypted with age before upload.
# Keeps 14 good nights here and (if Google Drive is connected) 14 nights on Google Drive. Only *.age files go to
# Drive. The 2am job needs only the public key; the password that opens the backups is Dilshan's alone.
# Runs as SYSTEM at 2am. Gitea is stopped for the dump (its queue files are locked while it runs; 10 min on 7 Nov),
# after it waits for running jobs and holds this PC's runners (#1455). Setup: backup-setup.ps1; restore: docs\RESTORE.md.
$ErrorActionPreference = "Continue"
$Root = "C:\gitea"
$Day  = Get-Date -Format yyyy-MM-dd
$Out  = "$Root\backups\$Day"
$Problems = @()
New-Item -ItemType Directory -Force $Out | Out-Null
. "$PSScriptRoot\backup-steps.ps1"  # Stamp, Say (each step straight to backup-<day>.log) and backup.lock (#1692)
Start-Transcript -Path "$Root\log\backup-$Day.transcript.log" -Append | Out-Null  # the tools' own output

$ConfigFile = "$Root\backup.config.json"  # paths and tools for the encrypted part, from backup-setup.ps1 (no secrets)
$Config = $null
try { $Config = Get-Content -Raw $ConfigFile -ErrorAction Stop | ConvertFrom-Json } catch {
  $Problems += "no backup password set up: run scripts\gitea\backup-setup.ps1 once"
}
$Helper = "$Root\backup_private.py"
$Counts = $null

# The ids of the jobs running on any runner, from Gitea's database (read only, no token). $null = unknown, never idle.
function Get-RunningJobs {
  if (-not $Config) { return $null }
  $raw = & $Config.python $Helper running-jobs --gitea-db "$Root\data\gitea.db"
  if ($LASTEXITCODE -ne 0) { Say "BUSY CHECK UNKNOWN ($LASTEXITCODE): $raw"; return $null }
  try { return ,@(($raw | ConvertFrom-Json).ids) } catch { Say "BUSY CHECK UNKNOWN: $raw"; return $null }
}

# #1455: stopping Gitea fails every job a runner is running. So first wait (30 min at most) until none runs, hold
# this PC's runners once idle (remote runners can't take a job while Gitea is down), check again, and only then stop
# Gitea. Queued jobs don't fail: they wait in Gitea and run once it and the runners are back.
$WaitCap = 30 * 60
# #1558: the held runners are written here before each is stopped. A run that is killed (reboot, time limit, a
# crashed PowerShell) never reaches its finally, which can leave a runner stopped. The next run starts what is listed.
$HeldFile = "$Root\backups\held-runners.txt"
function Save-Held($List) { if (@($List).Count -gt 0) { @($List) | Set-Content -Encoding ASCII $HeldFile } else { Remove-Item $HeldFile -ErrorAction SilentlyContinue } }
# #1648: the Docker guard may have the runners stopped on purpose (low disk, a planned pause, Docker down). Starting
# them then undoes its pause, so while paused_by is set they stay stopped and stay listed in held-runners.txt, to be
# started by a later run once the guard clears. Same rule as scripts\office-pc\runner_pause.py: any non-empty
# paused_by is a pause; no file or an unreadable one is no pause (with a warning), so a broken file can't stop the office.
# A missing file with a .bak next to it is read from the .bak, as the guard does (#1647: a full disk can leave only that).
$GuardState = "$Root\office-tools\docker_guard_state.json"
function Get-GuardPause {
  $file = $GuardState
  if (-not (Test-Path $file)) { $file = "$GuardState.bak" }
  if (-not (Test-Path $file)) { return "" }
  try { $st = Get-Content -Raw $file -ErrorAction Stop | ConvertFrom-Json -ErrorAction Stop }
  catch { Say "WARNING docker guard state unreadable ($($_.Exception.GetType().Name)): runners may run"; return "" }
  if ($st -and $st.paused_by) { return "$($st.paused_by)" }
  return ""
}
$Held = @()
if (Test-Path $HeldFile) {
  $Pause = Get-GuardPause
  foreach ($left in @(Get-Content $HeldFile | Where-Object { $_ -like "ARVEX runner*" })) {
    if ($Pause) { Say "runner start skipped: docker guard paused ($Pause): $left"; $Held += $left; continue }
    try { Start-ScheduledTask -TaskName $left -ErrorAction Stop; Say "runner started (left stopped by an earlier backup): $left" }
    catch { $Problems += "could not start the runner $left left stopped by an earlier backup: $_"; $Held += $left }
  }
  Save-Held $Held  # one that will not start stays listed, and the finally below tries it again
}
$Window = [ordered]@{ day = $Day; start = (Stamp); gitea_stopped = $null; gitea_started = $null; end = $null
                      waited_s = 0; cap_hit = $false; running_at_stop = @() }
$svc = Get-Service gitea -ErrorAction SilentlyContinue
$wasRunning = $svc -and $svc.Status -eq "Running"
$Tried = @()
try {
  if ($wasRunning) {
    Say "waiting for jobs"
    $waitFrom = Get-Date
    $first = $null
    while ($true) {
      $ids = Get-RunningJobs
      if ($null -eq $first -and $null -ne $ids) { $first = $ids.Count }
      if ($null -ne $ids -and $ids.Count -eq 0) {
        $busy = @(Get-ScheduledTask -TaskName "ARVEX runner*" -ErrorAction SilentlyContinue |
          Where-Object { $_.State -eq "Running" -and $Tried -notcontains $_.TaskName })
        if ($busy.Count -eq 0) { break }  # idle, every runner here held, and checked again after the last hold
        foreach ($task in $busy) {
          $Tried += $task.TaskName  # once each: one that won't stop must not keep this loop going
          $Held += $task.TaskName; Save-Held $Held  # listed before the stop: a stop that half-worked is still started again
          try { Stop-ScheduledTask -TaskName $task.TaskName -ErrorAction Stop; Say "runner stopped: $($task.TaskName)" }
          catch { $Problems += "could not hold the runner $($task.TaskName): $_" }
        }
        continue  # a runner may have taken a job in the gap: check again
      }
      if (((Get-Date) - $waitFrom).TotalSeconds -ge $WaitCap) {
        $Window.cap_hit = $true
        if ($null -ne $ids) { $Window.running_at_stop = $ids }
        if ($null -eq $ids) { Say "WAIT CAP: running jobs unknown after $($WaitCap / 60) min, stopping Gitea anyway" }
        else { Say "WAIT CAP: $($ids.Count) jobs still running (ids $($ids -join ', ')) after $($WaitCap / 60) min, stopping Gitea anyway" }
        break  # the runners running them are left alone: a hard stop would leave their containers behind (#1337)
      }
      Start-Sleep -Seconds 30
    }
    $Window.waited_s = [int]((Get-Date) - $waitFrom).TotalSeconds
    Say "waited $($Window.waited_s)s for $(if ($null -eq $first) { 'an unknown number of' } else { $first }) jobs; runners held: $(@($Held).Count)"
    Lock-Backup  # before the stop: the watchdog leaves Gitea alone while this run lives (#1692)
    try { Stop-Service gitea -ErrorAction Stop; $Window.gitea_stopped = Stamp; Say "gitea stopped" }
    catch { $Problems += "could not stop Gitea: $_" }
  }
  if ($Config) {
    if ($Window.gitea_stopped) { $Problems += @(Invoke-WalCheckpoint $Config.python $Helper "$Root\data\gitea.db") }  # #2357
    # Counted while Gitea is stopped, so they match the dump. The restore drill checks against them.
    $raw = & $Config.python $Helper counts --gitea-db "$Root\data\gitea.db" --repos-dir "$Root\repos"
    if ($LASTEXITCODE -eq 0) { $Counts = $raw | ConvertFrom-Json }
    if (-not $Counts) { $Problems += "could not count repos and issues ($LASTEXITCODE): $raw" }
  }
  Lock-Backup  # also when Gitea was already stopped: the watchdog must not start it under the dump
  Set-Location $Out; Say "dump started"
  & "$Root\gitea.exe" dump --config "$Root\custom\conf\app.ini" --work-path $Root --type zip --file "gitea-dump-$Day.zip"
  if ($LASTEXITCODE -ne 0) { $Problems += "gitea dump failed ($LASTEXITCODE)" } else { Say "dump done" }
} finally {
  # Gitea first, then the runners, also when something above threw: a runner left stopped stalls the office.
  if ($wasRunning) {
    try {
      Start-Service gitea -ErrorAction Stop
      $healthy = Wait-GiteaHealthy  # /api/healthz, 2 minutes at most
      $Window.gitea_started = Stamp
      if ($healthy) { Say "gitea started (healthy)" } else { Say "gitea started, not healthy"; $Problems += "Gitea started but was not healthy within 2 minutes" }
    } catch { Say "gitea start failed"; $Problems += "could not start Gitea again: $_" }
  }
  $Unstarted = @()
  $Pause = Get-GuardPause  # read again: the guard may have paused while the dump ran
  foreach ($name in $Held) {
    if ($Pause) { Say "runner start skipped: docker guard paused ($Pause): $name"; $Unstarted += $name; continue }
    try { Start-ScheduledTask -TaskName $name -ErrorAction Stop; Say "runner started: $name" }
    catch { $Problems += "could not start the runner $name again: $_"; $Unstarted += $name }
  }
  $Held = $Unstarted; Save-Held $Held  # one that would not start stays listed for the next run
  $Window.end = Stamp
  # The office self-check (#1455) flags jobs that failed inside this window, so a bad night can't go unseen.
  try { $Window | ConvertTo-Json -Compress | Set-Content -Encoding ASCII "$Root\backups\last-window.json" -ErrorAction Stop }
  catch { $Problems += "could not write last-window.json: $_" }
  Unlock-Backup  # last: Gitea is started (or could not be), and from here the watchdog looks after it (#1692)
}

Say "bundles"
Get-ChildItem "$Root\repos" -Directory | ForEach-Object {
  $owner = $_.Name
  Get-ChildItem $_.FullName -Directory -Filter *.git | ForEach-Object {
    $name = $_.Name -replace '\.git$', ''
    git -c safe.directory=* -C $_.FullName bundle create "$Out\$owner-$name.bundle" --all
    if ($LASTEXITCODE -ne 0) { $Problems += "bundle of $owner/$name failed ($LASTEXITCODE)" }
  }
}

# Encrypt (age, public key only). Prints paths, counts and skipped folders, never file contents.
$Encrypted = $false
if ($Counts) {
  Say "encrypt"
  $lines = & $Config.python $Helper night --config $ConfigFile --out $Out --day $Day `
    --repos $Counts.repos --issues $Counts.issues --repo-dirs $Counts.repo_dirs
  $code = $LASTEXITCODE
  $lines | ForEach-Object { Write-Host $_ }
  $sealed = @("gitea-dump-$Day.zip.age", "bundles-$Day.tar.age", "arvex-private-$Day.tar.age") | Where-Object { Test-Path "$Out\$_" }
  if ($code -eq 0 -and @($sealed).Count -eq 3) { $Encrypted = $true } else {
    $found = @($lines | Where-Object { $_ -like "PROBLEM: *" } | ForEach-Object { $_.Substring(9) })
    if ($found.Count -eq 0) { $found = @("encrypting the backup failed ($code)") }
    $Problems += $found
  }
}

# Copy to Google Drive once it is connected (C:\gitea\secrets\rclone.conf): encrypted files only, and only when
# the whole night went well (a failed bundle or dump must never show up as the restore's "newest good night").
# The password-protected key and the restore kit sit at the top of the folder, outside the day folders, so the
# restore can find them.
$Conf = "$Root\secrets\rclone.conf"
$Keep = @("--exclude", "/identity.age", "--exclude", "/restore-kit/**")
if ((Test-Path $Conf) -and $Encrypted -and $Problems.Count -eq 0) {
  Say "drive"
  & "$Root\tools\rclone.exe" --config $Conf copy $Out "gdrive:ARVEX-backups/$Day" --include "*.age"
  if ($LASTEXITCODE -ne 0) { $Problems += "Google Drive copy failed ($LASTEXITCODE)" }
  & "$Root\tools\rclone.exe" --config $Conf copyto "$Root\secrets\identity.age" "gdrive:ARVEX-backups/identity.age"
  if ($LASTEXITCODE -ne 0) { $Problems += "Google Drive copy of identity.age failed ($LASTEXITCODE)" }
  & "$Root\tools\rclone.exe" --config $Conf copy "$Root\restore-kit" "gdrive:ARVEX-backups/restore-kit"
  if ($LASTEXITCODE -ne 0) { $Problems += "Google Drive copy of the restore kit failed ($LASTEXITCODE)" }
}

if ($Problems.Count -eq 0) {
  # Only a good night may push older copies out. The key and the restore kit are never pruned.
  Get-ChildItem "$Root\backups" -Directory | Sort-Object Name -Descending | Select-Object -Skip 14 | Remove-Item -Recurse -Force
  if (Test-Path $Conf) {
    & "$Root\tools\rclone.exe" --config $Conf delete "gdrive:ARVEX-backups" --min-age 15d @Keep
    & "$Root\tools\rclone.exe" --config $Conf rmdirs "gdrive:ARVEX-backups" --leave-root
  }
  "ok $(Get-Date -Format s)" | Set-Content "$Root\backups\last-ok.txt"
} else {
  "FAILED $(Get-Date -Format s): $($Problems -join '; ')" | Set-Content "$Root\backups\last-failed.txt"
  $Problems | ForEach-Object { Say "PROBLEM: $_" }
  # Push Dilshan (#1486): Send-FailurePush is in backup-push.ps1 next to this script (a missing file lands in the catch).
  try { . "$PSScriptRoot\backup-push.ps1"; Send-FailurePush $Problems }
  catch { Write-Host "PROBLEM: could not send the failure push: $($_.Exception.GetType().Name)" }
}
Stop-Transcript | Out-Null
if ($Problems.Count -ne 0) { exit 1 }

# The nightly backup's step log and lock (#1692), dot-sourced by backup.ps1 and gitea-watchdog.ps1 from the same
# folder. On 18 Nov the backup was killed with Gitea stopped: its finally never ran, and the transcript (buffered) was
# empty. So each step is appended straight to the log file as it happens, and backup.lock tells gitea-watchdog.ps1
# that a live backup has Gitea stopped on purpose. A killed backup leaves the lock behind, but its pid is gone (or
# the lock is over an hour old), and the watchdog then starts Gitea. No secrets in either file.
if (-not $LogFile) { $LogFile = "$Root\log\backup-$Day.log" }  # the watchdog sets its own before dot-sourcing
$LockFile = "$Root\backups\backup.lock"
$Locked   = $false

function Stamp { (Get-Date).ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'") }

# True once Gitea answers /api/healthz with 200, false after $Minutes. Shared by the backup's finally and the watchdog.
function Wait-GiteaHealthy([int]$Minutes = 2) {
  $until = (Get-Date).AddMinutes($Minutes)
  while ((Get-Date) -lt $until) {
    try { if ((Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 "http://127.0.0.1:3000/api/healthz").StatusCode -eq 200) { return $true } } catch {}
    Start-Sleep -Seconds 5
  }
  return $false
}
function Say($text) {
  $line = "$(Get-Date -Format s) $text"
  Write-Host $line
  # Opened, appended and closed per line, so a killed run keeps every line before it.
  try { Add-Content -Encoding UTF8 -Path $LogFile -Value $line -ErrorAction Stop } catch { Write-Host "WARNING step log not written ($($_.Exception.GetType().Name))" }
}

# Written once, before Gitea stops (or the dump starts), so the watchdog never reads half a file. The pid and its
# start time together name this run: a reused pid has another start time.
function Lock-Backup {
  if ($script:Locked) { return }
  $me = Get-Process -Id $PID
  $lock = [ordered]@{ pid = $PID; pid_start = $me.StartTime.ToUniversalTime().ToString("yyyy-MM-dd'T'HH:mm:ss'Z'"); start = (Stamp) }
  try { $lock | ConvertTo-Json -Compress | Set-Content -Encoding ASCII $LockFile -ErrorAction Stop; $script:Locked = $true }
  catch { Say "WARNING backup.lock not written ($($_.Exception.GetType().Name)): the watchdog may start Gitea under the dump" }
}

# #2357: Gitea's write log (gitea.db-wal, 1.9 GB on 2 Dec) folded into gitea.db and cut to 0 bytes, so it can't
# outlive the night. backup.ps1 calls it only once Gitea is confirmed stopped, before the dump. Logs the sizes; outputs
# nothing when it worked, or the problem line for $Problems (the backup still goes ahead).
function Invoke-WalCheckpoint($Python, $Helper, $Db) {
  $raw = & $Python $Helper checkpoint --gitea-db $Db
  if ($LASTEXITCODE -eq 0) { Say "checkpoint: $raw" } else { "WAL checkpoint failed ($LASTEXITCODE): $raw" }
}

# The last thing the finally does, once Gitea was started again (or could not be).
function Unlock-Backup {
  if (-not $script:Locked) { return }
  Remove-Item $LockFile -ErrorAction SilentlyContinue
  $script:Locked = $false
}

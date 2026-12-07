# Bring ARVEX back from the encrypted Google Drive backup (#1030). Beginner guide: docs\RESTORE.md.
#   RESTORE-ARVEX.bat                     fresh laptop: install the tools, restore Gitea, .env, data\, start ARVEX
#   RESTORE-ARVEX.bat -Drill D:\drill     practice run into an empty scratch folder only, ends DRILL PASS or DRILL FAIL
#   RESTORE-ARVEX.bat -Day 2026-11-05     a given night instead of the newest good one
# It asks for your backup password once. The opened key stays in this window's memory, never on disk.
# Safe to run again: anything already on this PC (.env, data\, Gitea's database, the secrets) is replaced only after
# you say yes, and a .bak copy is kept. No transcript: nothing typed or shown here is logged.
param(
  [string]$Drill = "",
  [string]$Day = "",
  [string]$ArvexRoot = "$env:USERPROFILE\ARVEX",
  [string]$GiteaRoot = "C:\gitea",
  [switch]$Keep
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Helper = Join-Path $PSScriptRoot "backup_private.py"
. (Join-Path $PSScriptRoot "restore-helpers.ps1")  # Update-Path, Install-Missing, Find-Python, Invoke-Helper, Restore-Item
$Stamp = Get-Date -Format yyyyMMdd-HHmmss
$Drilling = [bool]$Drill
if ($Drilling) {
  $Work = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Drill)
  foreach ($live in @($ArvexRoot, $GiteaRoot)) {
    $l = [IO.Path]::GetFullPath($live).TrimEnd('\') + '\'
    if (($Work.TrimEnd('\') + '\').StartsWith($l, [StringComparison]::OrdinalIgnoreCase) -or
        $l.StartsWith($Work.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
      Write-Host "DRILL FAIL: the drill folder must be outside $live. Pick an empty scratch folder such as D:\drill."
      exit 1
    }
  }
  if ((Test-Path $Work) -and (Get-ChildItem -Force $Work | Select-Object -First 1)) {
    Write-Host "DRILL FAIL: $Work is not empty. The drill needs an empty folder."
    exit 1
  }
  $GRoot = "$Work\gitea"; $ARoot = "$Work\ARVEX"; $MemoryDir = "$Work\claude-memory"
} else {
  $Work = "$env:USERPROFILE\ARVEX-restore"
  $GRoot = $GiteaRoot; $ARoot = $ArvexRoot
  $MemoryDir = Join-Path $env:USERPROFILE (".claude\projects\" + ($ArvexRoot -replace '[:\\/]', '-') + "\memory")
}
$Dl = "$Work\download"; $Plain = "$Work\plain"
New-Item -ItemType Directory -Force $Dl, $Plain | Out-Null

$Conf = $null; $Key = $null; $exitCode = 1
try {
  Write-Host "1/6 Tools (Git, Python, age, rclone)" -ForegroundColor Cyan
  Install-Missing "git" "Git.Git"
  if (-not (Find-Python)) { winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements | Out-Host; Update-Path }
  $script:Py = Find-Python
  if (-not $script:Py) { throw "Python didn't install. Close this window and run RESTORE-ARVEX.bat again." }
  Install-Missing "age" "FiloSottile.age"
  Install-Missing "rclone" "Rclone.Rclone"

  Write-Host "2/6 Google Drive" -ForegroundColor Cyan
  $Conf = "$Work\rclone-restore.conf"
  if (Test-Path "$GiteaRoot\secrets\rclone.conf") {
    Copy-Item "$GiteaRoot\secrets\rclone.conf" $Conf  # a copy: this run never changes the live sign-in
  } else {
    Write-Host "  Your browser opens: sign in with the ARVEX Google account and click Allow."
    rclone --config $Conf config create gdrive drive scope=drive.readonly | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Google Drive sign-in didn't finish. Run RESTORE-ARVEX.bat again." }
  }
  $list = rclone --config $Conf lsf -R --files-only "gdrive:ARVEX-backups"
  if ($LASTEXITCODE -ne 0) { throw "Couldn't list Google Drive folder ARVEX-backups (rclone exit $LASTEXITCODE)." }
  $dayArgs = @(); if ($Day) { $dayArgs = @("--day", $Day) }
  $picked = $list | & $script:Py[0] @($script:Py | Select-Object -Skip 1) $Helper pick-day @dayArgs
  if ($LASTEXITCODE -ne 0) { throw "$picked" }
  $Day = "$picked".Trim()
  Write-Host "  Newest good backup: $Day. Downloading ..."
  rclone --config $Conf copy "gdrive:ARVEX-backups/$Day" $Dl --include "*.age"
  if ($LASTEXITCODE -ne 0) { throw "Download failed (rclone exit $LASTEXITCODE). Check the internet and run this again." }
  rclone --config $Conf copyto "gdrive:ARVEX-backups/identity.age" "$Dl\identity.age"
  if ($LASTEXITCODE -ne 0) { throw "identity.age is missing on Google Drive (ARVEX-backups\identity.age)." }

  Write-Host "3/6 Your backup password" -ForegroundColor Cyan
  foreach ($try in 1..3) {
    $Key = & age -d "$Dl\identity.age"
    if ($LASTEXITCODE -eq 0 -and $Key) { break }
    $Key = $null
    Write-Host "  That password didn't open the key." -ForegroundColor Yellow
  }
  if (-not $Key) { throw "Wrong password three times. Find it in your password manager and run this again." }
  function Open-Archive([string]$Name, [string]$To) {
    $Key | & age -d -i - -o $To "$Dl\$Name"
    if ($LASTEXITCODE -ne 0) { throw "Couldn't decrypt $Name (age exit $LASTEXITCODE)." }
  }
  Open-Archive "arvex-private-$Day.tar.age" "$Plain\private.tar"
  Invoke-Helper extract --archive "$Plain\private.tar" --dest "$Plain\private" | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "The private archive didn't unpack." }
  $Manifest = "$Plain\private\manifest.json"
  Invoke-Helper check-hashes --manifest $Manifest --dir $Dl
  if ($LASTEXITCODE -ne 0) { throw "The downloaded backup doesn't match its own record. Try again, or pick another night with -Day." }
  Open-Archive "gitea-dump-$Day.zip.age" "$Plain\dump.zip"
  Open-Archive "bundles-$Day.tar.age" "$Plain\bundles.tar"
  $Key = $null
  Invoke-Helper extract --archive "$Plain\bundles.tar" --dest "$Plain\bundles" | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "The repo bundles didn't unpack." }
  Expand-Archive "$Plain\dump.zip" "$Plain\dump" -Force
  Write-Host "  All three archives opened." -ForegroundColor Green

  Write-Host "4/6 Gitea (code, issues, pull requests) and the office secrets" -ForegroundColor Cyan
  $giteaRestored = $false; $db ="$GRoot\data\gitea.db"
  $replaceGitea = -not (Test-Path $db)
  if (-not $replaceGitea) {
    $answer = Read-Host "  Gitea already has a database at $db. Replace Gitea's data with the backup? Copies are kept as .bak-$Stamp (y/N)"
    $replaceGitea = $answer -match '^(y|yes)$'
    $svc = Get-Service gitea -ErrorAction SilentlyContinue; $up = $svc -and $svc.Status -eq "Running"
    $wd = Get-ScheduledTask 'ARVEX Gitea watchdog' -ErrorAction SilentlyContinue  # an enabled one restarts Gitea mid-restore
    if ($replaceGitea -and ($up -or ($wd -and $wd.State -ne "Disabled"))) { throw "Gitea or its watchdog is running. Stop them first (as administrator: Disable-ScheduledTask 'ARVEX Gitea watchdog'; Stop-Service gitea), then run this again." }
    if ($replaceGitea) { foreach ($d in "data", "repos") { if (Test-Path "$GRoot\$d") { Move-Item "$GRoot\$d" "$GRoot\$d.bak-$Stamp" } } }
  }
  if ($replaceGitea) {
    New-Item -ItemType Directory -Force "$GRoot\custom\conf", "$GRoot\log", "$GRoot\backups" | Out-Null
    $ini = @("$Plain\dump\app.ini", "$Plain\dump\custom\conf\app.ini") | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $ini) { throw "The Gitea dump has no app.ini." }
    if (Test-Path "$GRoot\custom\conf\app.ini") { Copy-Item "$GRoot\custom\conf\app.ini" "$GRoot\custom\conf\app.ini.bak-$Stamp" }
    Copy-Item $ini "$GRoot\custom\conf\app.ini" -Force
    foreach ($d in "repos", "data") {
      New-Item -ItemType Directory -Force "$GRoot\$d" | Out-Null
      if (Test-Path "$Plain\dump\$d") { Copy-Item -Recurse -Force "$Plain\dump\$d\*" "$GRoot\$d\" }
    }
    if (Test-Path "$Plain\dump\gitea-db.sql") {
      Remove-Item $db -ErrorAction SilentlyContinue
      Invoke-Helper restore-db --sql "$Plain\dump\gitea-db.sql" --db $db
      if ($LASTEXITCODE -ne 0) { throw "Gitea's database didn't rebuild from the dump." }
    }
    $giteaRestored = $true
    Write-Host "  Gitea data : restored"
  } else { Write-Host "  Gitea data : kept yours" }
  foreach ($name in "secrets", "office-tools", "dashboard", "setup") {
    Restore-Item "$Plain\private\extra\$name" "$GRoot\$name" "$GRoot\$name" | Out-Null
  }

  Write-Host "5/6 ARVEX (code, .env, data, Claude Code memory)" -ForegroundColor Cyan
  if (-not (Test-Path "$ARoot\.git")) {
    git clone -q "$Plain\bundles\arvex-ARVEX.bundle" $ARoot
    if ($LASTEXITCODE -ne 0) { throw "Couldn't unpack the ARVEX code from its bundle." }
    $url = (Select-String -Path "$GRoot\custom\conf\app.ini" -Pattern '^ROOT_URL\s*=\s*(.+)$' -ErrorAction SilentlyContinue).Matches |
      Select-Object -First 1 | ForEach-Object { $_.Groups[1].Value.Trim().TrimEnd('/') }
    if ($url -and -not $Drilling) { git -C $ARoot remote set-url origin "$url/arvex/ARVEX.git" }
    Write-Host "  ARVEX code : restored"
  } else { Write-Host "  ARVEX code : already here, left as it is" }
  Restore-Item "$Plain\private\arvex\.env" "$ARoot\.env" ".env" | Out-Null
  Restore-Item "$Plain\private\arvex\data" "$ARoot\data" "data\" | Out-Null
  Restore-Item "$Plain\private\claude-memory" $MemoryDir "Claude Code memory" | Out-Null

  Write-Host "6/6 Check and start" -ForegroundColor Cyan
  if ($giteaRestored -and -not $Drilling) {
    try {
      $domain = ((Select-String -Path "$GRoot\custom\conf\app.ini" -Pattern '^DOMAIN\s*=\s*(.+)$').Matches[0].Groups[1].Value).Trim()
      & "$ARoot\scripts\gitea\install-gitea.ps1" -HostName $domain
      Write-Host "  Windows asks 'Allow changes?' for the Gitea service: click Yes."
      Start-Process powershell -Verb RunAs -Wait -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$GRoot\setup\install-as-admin.ps1`""
    } catch {
      Write-Host "  Gitea didn't finish setting up: $($_.Exception.Message)" -ForegroundColor Yellow
      Write-Host "  Sign in to Tailscale, then run scripts\gitea\install-gitea.ps1 and C:\gitea\setup\RUN-ME-AS-ADMIN.bat (docs\RESTORE.md)."
    }
  }
  $venvPy = "$ARoot\.venv\Scripts\python.exe"
  if ($Drilling -and (Test-Path "$ArvexRoot\.venv\Scripts\python.exe")) { $venvPy = "$ArvexRoot\.venv\Scripts\python.exe" }  # reuse, install nothing
  if (-not (Test-Path $venvPy)) {
    & powershell -NoProfile -ExecutionPolicy Bypass -File "$ARoot\scripts\setup.ps1" -InstallPython
    if ($LASTEXITCODE -ne 0) { throw "ARVEX setup failed. See the messages above." }
    $venvPy = "$ARoot\.venv\Scripts\python.exe"
  }
  Push-Location $ARoot  # python -m arvex loads the ARVEX in this folder (the drill's copy when drilling)
  try {
    $ErrorActionPreference = "Continue"
    & $venvPy -m arvex --check
    $checkExit = $LASTEXITCODE
    $ErrorActionPreference = "Stop"
  } finally { Pop-Location }

  if ($Drilling) {
    Invoke-Helper drill --manifest $Manifest --gitea-db "$GRoot\data\gitea.db" --repos-dir "$GRoot\repos" `
      --data-dir "$ARoot\data" --check-exit $checkExit
    $exitCode = $LASTEXITCODE
  } elseif ($checkExit -eq 0) {
    Start-Process "$ARoot\scripts\run.bat"
    Write-Host "`nDONE. ARVEX is starting. Now do the sign-ins by hand: docs\RESTORE.md, part 3." -ForegroundColor Green
    $exitCode = 0
  } else {
    Write-Host "`nRestored, but the ARVEX check found problems (above). Fix them, then double-click scripts\run.bat." -ForegroundColor Yellow
    $exitCode = 1
  }
} catch {
  Write-Host $_.Exception.Message -ForegroundColor Red
  if ($Drilling) { Write-Host "DRILL FAIL: $($_.Exception.Message)" }
  $exitCode = 1
} finally {
  $Key = $null
  # The decrypted copies and the Drive sign-in copy hold secrets in plain text: never leave them behind.
  Remove-Item -Recurse -Force $Plain, "$Work\rclone-restore.conf" -ErrorAction SilentlyContinue
  if ($Drilling -and -not $Keep) {
    Remove-Item -Recurse -Force $Work -ErrorAction SilentlyContinue
    Write-Host "The drill copy in $Work was deleted (it held your secrets). Add -Keep to look at it."
  } elseif (-not $Drilling) { Remove-Item -Recurse -Force $Work -ErrorAction SilentlyContinue }
}
exit $exitCode

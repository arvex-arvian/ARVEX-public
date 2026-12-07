# One-time setup of the encrypted nightly backup (#1030). Run it on the Gitea host, in a normal PowerShell window,
# from the ARVEX folder:
#   powershell -ExecutionPolicy Bypass -File scripts\gitea\backup-setup.ps1
# It makes an age key pair. The 2am job gets only the public key, so it can lock the backups but never open them.
# The private key is locked with a password you choose (age asks for it; nothing here ever sees it) and kept as
# C:\gitea\secrets\identity.age, which also goes to Google Drive. No transcript: nothing typed here is logged.
# Safe to run again: it keeps an existing key unless you ask for a new one.
param(
  [string]$ArvexRoot = (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent),
  [string]$ClaudeMemory = ""
)
$ErrorActionPreference = "Stop"
$Root     = "C:\gitea"
$Secrets  = "$Root\secrets"
$Identity = "$Secrets\identity.age"
$Recipient = "$Secrets\backup-recipient.txt"
if (-not (Test-Path $Root)) { throw "No Gitea in $Root. Run scripts\gitea\install-gitea.ps1 first." }
if (-not $ClaudeMemory) {
  # Claude Code keeps a project's memory under a folder named after the project path: C:\Users\x\ARVEX -> C--Users-x-ARVEX
  $ClaudeMemory = Join-Path $env:USERPROFILE (".claude\projects\" + ($ArvexRoot -replace '[:\\/]', '-') + "\memory")
}

function Find-Exe([string]$Name, [string]$WingetId) {
  $cmd = Get-Command $Name -ErrorAction SilentlyContinue
  if (-not $cmd) {
    Write-Host "Installing $Name (winget) ..." -ForegroundColor Cyan
    winget install -e --id $WingetId --accept-package-agreements --accept-source-agreements | Out-Host
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
    $cmd = Get-Command $Name -ErrorAction SilentlyContinue
    if (-not $cmd) { throw "$Name is not installed. Open a new PowerShell window and run this again." }
  }
  $item = Get-Item $cmd.Source
  if ($item.LinkType -and $item.Target) { return @($item.Target)[0] }  # winget's link: copy the real program
  return $cmd.Source
}

Write-Host "1/4 age, the encryption tool" -ForegroundColor Cyan
New-Item -ItemType Directory -Force "$Root\tools", "$Root\restore-kit" | Out-Null
# SYSTEM can't see this account's PATH, so the 2am job uses copies next to rclone.exe.
$ageExe = Find-Exe "age" "FiloSottile.age"
Copy-Item $ageExe "$Root\tools\age.exe" -Force
Copy-Item (Join-Path (Split-Path $ageExe) "age-keygen.exe") "$Root\tools\age-keygen.exe" -Force
$Age = "$Root\tools\age.exe"

Write-Host "2/4 Your backup password" -ForegroundColor Cyan
$make = -not (Test-Path $Identity)
if (-not $make) {
  $answer = Read-Host "  A backup key already exists. Make a new one? Older backups then still need the OLD password (y/N)"
  $make = $answer -match '^(y|yes)$'
  if ($make) { Move-Item $Identity "$Identity.old-$(Get-Date -Format yyyyMMdd-HHmmss)" }
}
if ($make) {
  Write-Host "  Choose a long password: 20+ characters, or 5 random words. Don't leave it empty."
  Write-Host "  If you lose it, the backups can't be opened by anyone, including you."
  Write-Host "  age asks for it twice now, then once more to check it."
  # cmd's pipe passes the key byte for byte and only in memory; age reads the password from the keyboard itself.
  cmd /c "`"$Root\tools\age-keygen.exe`" 2>nul | `"$Age`" -p -o `"$Identity`""
  if ($LASTEXITCODE -ne 0 -or -not (Test-Path $Identity)) { Remove-Item $Identity -ErrorAction SilentlyContinue; throw "Making the key failed. Run this again." }
}
# Open the key once: proves the password works and gives the public key. The private key stays in memory only.
$key = & $Age -d $Identity
if ($LASTEXITCODE -ne 0) { $key = $null; throw "That password didn't open the key. Run this again (answer y to make a new key if you forgot it)." }
$public = ($key | Where-Object { $_ -match '^# public key: (age1\w+)' } | ForEach-Object { $Matches[1] } | Select-Object -First 1)
$key = $null
if (-not $public) { throw "The key file has no public key line. Run this again and make a new key." }
Set-Content -Encoding ASCII -NoNewline $Recipient $public
Write-Host "  Password checked." -ForegroundColor Green

Write-Host "3/4 What goes in the backup" -ForegroundColor Cyan
$py = Join-Path $ArvexRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "No ARVEX Python at $py. Run scripts\setup.bat first." }
$config = [ordered]@{
  age          = $Age
  recipient    = $Recipient
  python       = $py
  arvex_root   = $ArvexRoot
  claude_memory = $ClaudeMemory
  extra        = @("$Root\secrets", "$Root\office-tools", "$Root\dashboard", "$Root\setup")
}
$config | ConvertTo-Json | Set-Content -Encoding UTF8 "$Root\backup.config.json"
foreach ($p in @("$ArvexRoot\.env", "$ArvexRoot\data", $ClaudeMemory) + $config.extra) {
  Write-Host ("  " + $(if (Test-Path $p) { "[x] " } else { "[ ] (not here, skipped) " }) + $p)
}

Write-Host "4/4 Nightly script and restore kit" -ForegroundColor Cyan
Copy-Item "$PSScriptRoot\backup.ps1", "$PSScriptRoot\backup-steps.ps1", "$PSScriptRoot\backup-push.ps1",
  "$PSScriptRoot\gitea-watchdog.ps1", "$PSScriptRoot\backup_private.py",
  "$PSScriptRoot\backup_common.py", "$PSScriptRoot\backup_night.py", "$PSScriptRoot\backup_restore.py" "$Root\" -Force
Copy-Item "$PSScriptRoot\restore.ps1", "$PSScriptRoot\restore-helpers.ps1", "$PSScriptRoot\backup_private.py",
  "$PSScriptRoot\backup_common.py", "$PSScriptRoot\backup_night.py", "$PSScriptRoot\backup_restore.py",
  "$PSScriptRoot\RESTORE-ARVEX.bat", (Join-Path $ArvexRoot "docs\RESTORE.md") "$Root\restore-kit\" -Force

Write-Host ""
Write-Host "DONE. From tonight's 2am backup on, everything is encrypted, and Google Drive gets identity.age" -ForegroundColor Green
Write-Host "and the restore kit (folder ARVEX-backups\restore-kit)." -ForegroundColor Green
Write-Host "Then double-click scripts\gitea\RUN-ME-AS-ADMIN.bat once: it registers the Gitea watchdog (#1692)." -ForegroundColor Green
Write-Host "Save your password in your password manager or on paper now. Never in Drive, the repo, an email or a chat." -ForegroundColor Yellow

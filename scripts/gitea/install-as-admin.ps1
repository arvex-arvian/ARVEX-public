# ARVEX code server (Gitea): the steps that need administrator rights. Run once, after
# install-gitea.ps1. Safe to run again: it skips what is already done.
# The test runner is set up separately with join-runner.ps1 (the same on every laptop).
$ErrorActionPreference = "Stop"
$Root = "C:\gitea"
$Ini  = "$Root\custom\conf\app.ini"
$Url  = ((Select-String -Path $Ini -Pattern '^ROOT_URL\s*=\s*(.+)$').Matches[0].Groups[1].Value).Trim()

Write-Host "1/5 Your admin login for Gitea" -ForegroundColor Cyan
$users = & "$Root\gitea.exe" admin user list --config $Ini 2>$null
if (-not ($users -match "\bdilshan\b")) {
  $email = Read-Host "  Your email address (for the Gitea account only)"
  while ($true) {
    $p1 = Read-Host "  Type a new password (14+ characters, with a capital letter and a number)" -AsSecureString
    $p2 = Read-Host "  Type it again" -AsSecureString
    $a = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($p1))
    $b = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($p2))
    if ($a -ne $b) { Write-Host "  They did not match. Try again." -ForegroundColor Yellow; continue }
    if ($a.Length -lt 14 -or $a -cnotmatch '[A-Z]' -or $a -cnotmatch '[a-z]' -or $a -notmatch '\d') {
      Write-Host "  Too weak. Use 14+ characters with a capital, a small letter and a number." -ForegroundColor Yellow; continue
    }
    & "$Root\gitea.exe" admin user create --config $Ini --username dilshan --email $email.Trim() --admin --password $a --must-change-password=false | Out-Null
    $ok = $LASTEXITCODE -eq 0
    $a = $null; $b = $null
    if (-not $ok) { throw "Creating the user failed. See the message above." }
    break
  }
  Write-Host "  Created user 'dilshan'." -ForegroundColor Green
} else { Write-Host "  Already there." }

Write-Host "2/5 Gitea starts with Windows (service 'gitea')..." -ForegroundColor Cyan
if (-not (Get-Service gitea -ErrorAction SilentlyContinue)) {
  # A copy started by hand (before this step) would hold the port.
  Get-Process gitea -ErrorAction SilentlyContinue | Stop-Process -Force
  sc.exe create gitea start= delayed-auto DisplayName= "ARVEX Gitea" binPath= "`"$Root\gitea.exe`" web --config `"$Ini`" --work-path `"$Root`"" | Out-Null
  if ($LASTEXITCODE -ne 0) { throw "Could not create the gitea service." }
  sc.exe failure gitea reset= 86400 actions= restart/10000/restart/30000/restart/60000 | Out-Null
}
Start-Service gitea

Write-Host "3/5 Only administrators and this account can change C:\gitea..." -ForegroundColor Cyan
icacls $Root /inheritance:r /grant:r "${env:USERNAME}:(OI)(CI)F" "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" /T /C /Q | Out-Null

Write-Host "4/5 Nightly backup at 2am (task 'ARVEX Gitea backup') and the Gitea watchdog..." -ForegroundColor Cyan
# Run from the ARVEX folder, this also puts the newest backup and watchdog scripts next to Gitea (#1692).
$Scripts = @("backup.ps1", "backup-steps.ps1", "backup-push.ps1", "gitea-watchdog.ps1")
if ($PSScriptRoot -ne "$Root\setup") {
  foreach ($f in $Scripts) { if (Test-Path "$PSScriptRoot\$f") { Copy-Item "$PSScriptRoot\$f" "$Root\" -Force } }
}
# Both tasks run these as SYSTEM, so one that another account can change would run with full rights. Step 3 set
# the rights on C:\gitea; check them before any task is registered: Everyone, Authenticated Users and Users must
# not be able to write, delete or re-permission them.
$OpenSids = @("S-1-1-0", "S-1-5-11", "S-1-5-32-545")
$WriteMask = 0x500D0006  # write data, append, delete, change permissions, take ownership, generic write/all
foreach ($f in @($Root) + @($Scripts | ForEach-Object { "$Root\$_" })) {
  if (-not (Test-Path $f)) { throw "$f is missing. Run scripts\gitea\RUN-ME-AS-ADMIN.bat from the ARVEX folder." }
  foreach ($ace in (Get-Acl $f).Access) {
    try { $sid = $ace.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value } catch { $sid = "" }
    if ($ace.AccessControlType -eq "Allow" -and $OpenSids -contains $sid -and ([int64]$ace.FileSystemRights -band $WriteMask)) {
      throw "$f can be changed by $($ace.IdentityReference), and SYSTEM runs it. Fix the rights on $Root first."
    }
  }
}
$bact = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File $Root\backup.ps1"
$btrg = New-ScheduledTaskTrigger -Daily -At 2am
# #1692: without -DontStopIfGoingOnBatteries Task Scheduler ends the backup when the laptop goes on battery, with
# Gitea stopped. No -ExecutionTimeLimit: the default is 72 hours, far over the backup's 30-minute wait and dump.
$bset = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -WakeToRun
Register-ScheduledTask -TaskName "ARVEX Gitea backup" -Action $bact -Trigger $btrg -Settings $bset -User "SYSTEM" -RunLevel Highest -Force | Out-Null
# Starts the gitea service when it is stopped and no live backup owns it (gitea-watchdog.ps1). Its only action.
$wact = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File $Root\gitea-watchdog.ps1"
$wtrg = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)
$wset = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5) `
  -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
Register-ScheduledTask -TaskName "ARVEX Gitea watchdog" -Action $wact -Trigger $wtrg -Settings $wset -User "SYSTEM" -RunLevel Highest -Force | Out-Null

Write-Host "5/5 Do not sleep while plugged in..." -ForegroundColor Cyan
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0

Start-Sleep 5
try {
  Invoke-WebRequest http://127.0.0.1:3000/user/login -UseBasicParsing | Out-Null
  Write-Host "`nDONE. Open $Url and sign in as 'dilshan'." -ForegroundColor Green
} catch { Write-Host "`nGitea did not answer yet. The log is in C:\gitea\log" -ForegroundColor Red }
Read-Host "Press Enter to close"

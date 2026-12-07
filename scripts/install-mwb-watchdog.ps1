# Registers the Mouse Without Borders watchdog (#1942) as one scheduled task, "ARVEX MWB watchdog": at sign-in and
# every minute, hidden (pythonw), as the signed-in user, no admin rights. Run it once on each of DILSHAN and PRIVATE,
# in PowerShell from the ARVEX folder:
#
#   powershell -ExecutionPolicy Bypass -File scripts\install-mwb-watchdog.ps1
#
# First create data\mwb.local.json on that PC (git-ignored, never committed) with three keys:
#   exe (the MouseWithoutBorders.exe path), peer_lan (the other PC's LAN address), peer_tailnet (its tailnet address)
# Then try:  python scripts\mwb_watchdog.py --dry-run
# It also removes the old reconnect task from #1875 / #1908, so only this one mechanism is left.
# Remove: Unregister-ScheduledTask -TaskName "ARVEX MWB watchdog" -Confirm:$false

$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) { Write-Error "Not found: $pythonw. Run scripts\setup.ps1 first."; exit 1 }
if ($env:COMPUTERNAME -notin @("DILSHAN", "PRIVATE")) { Write-Error "This PC is $env:COMPUTERNAME, not DILSHAN or PRIVATE."; exit 1 }
if (-not (Test-Path (Join-Path $root "data\mwb.local.json"))) { Write-Error "Create data\mwb.local.json first (see the top of this script)."; exit 1 }

$name = "ARVEX MWB watchdog"
$script = Join-Path $root "scripts\mwb_watchdog.py"
$action = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$script`"" -WorkingDirectory $root
$logon = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$every = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -Hidden `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
try {
    Register-ScheduledTask -TaskName $name -Action $action -Trigger @($logon, $every) -Settings $settings -Force | Out-Null
    Get-ScheduledTask | Where-Object { $_.TaskName -like "*MWB*Reconnect*" -or $_.TaskName -eq "Reconnect" } |
        ForEach-Object { Unregister-ScheduledTask -TaskName $_.TaskName -Confirm:$false; Write-Host "Removed old task '$($_.TaskName)'." }
} catch {
    Write-Error "Scheduled task setup failed: $($_.Exception.Message)"; exit 1
}
Write-Host "Registered '$name' (at sign-in and every minute)."

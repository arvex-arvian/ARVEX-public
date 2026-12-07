# Makes the shared mouse survive a reboot (#1875). Registers two scheduled tasks with fixed names, on this PC:
#   "ARVEX PowerToys start"                 starts PowerToys at sign-in (skipped when it is already running)
#   "ARVEX MouseWithoutBorders Reconnect"   runs scripts\mwb_reconnect.ps1 one minute after sign-in: restarts
#                                           PowerToys once when port 15100/15101 has no ESTABLISHED link
# Run once on each PC (DILSHAN and PRIVATE), in PowerShell from the ARVEX folder, signed in as Dilshan:
#
#   powershell -ExecutionPolicy Bypass -File scripts\install-mwb.ps1
#
# Safe to run again: both tasks are replaced. It only registers tasks; it opens no port and changes no firewall rule.
# Remove: Unregister-ScheduledTask -TaskName "ARVEX PowerToys start" -Confirm:$false
#         Unregister-ScheduledTask -TaskName "ARVEX MouseWithoutBorders Reconnect" -Confirm:$false
# After a restart, check: Get-ScheduledTaskInfo "ARVEX MouseWithoutBorders Reconnect" (LastTaskResult 0)
# and the last line of data\mwb_reconnect.log.

$root = Split-Path -Parent $PSScriptRoot
if ($env:COMPUTERNAME -notin @("DILSHAN", "PRIVATE")) { Write-Error "This PC is $env:COMPUTERNAME, not DILSHAN or PRIVATE."; exit 1 }
$exe = @((Join-Path $env:LOCALAPPDATA "PowerToys\PowerToys.exe"), (Join-Path $env:ProgramFiles "PowerToys\PowerToys.exe")) |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $exe) { Write-Error "PowerToys.exe not found. Install PowerToys first."; exit 1 }
$script = Join-Path $root "scripts\mwb_reconnect.ps1"
if (-not (Test-Path $script)) { Write-Error "Not found: $script"; exit 1 }

$user = "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 5)

$startCommand = "if (-not (Get-Process -Name 'PowerToys' -ErrorAction SilentlyContinue)) { Start-Process -FilePath '$exe' }"
$startAction = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -Command `"$startCommand`""
$startTrigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$checkTrigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$checkTrigger.Delay = "PT1M"
$checkAction = New-ScheduledTaskAction -Execute "powershell.exe" -WorkingDirectory $root `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
try {
    Register-ScheduledTask -TaskName "ARVEX PowerToys start" -Action $startAction -Trigger $startTrigger -Settings $settings -Force | Out-Null
    Register-ScheduledTask -TaskName "ARVEX MouseWithoutBorders Reconnect" -Action $checkAction -Trigger $checkTrigger -Settings $settings -Force | Out-Null
} catch {
    Write-Error "Register-ScheduledTask failed: $($_.Exception.Message)"; exit 1
}
Write-Host "Registered 'ARVEX PowerToys start' and 'ARVEX MouseWithoutBorders Reconnect' on $env:COMPUTERNAME."

# Registers the office alarm (scripts/office_alarm.py) as a Windows scheduled task that runs every 5 minutes.
# Dilshan runs this himself, once, in PowerShell from the ARVEX folder:
#
#   powershell -ExecutionPolicy Bypass -File scripts\install-office-alarm.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\install-office-alarm.ps1 -Outside dilshan.example.ts.net   # on PRIVATE
#
# Add -RunWhenLoggedOff to keep it running after you sign out (Windows asks for your password once).
# Remove it with:  Unregister-ScheduledTask -TaskName "ARVEX office alarm" -Confirm:$false
#
# Register-ScheduledTask rather than schtasks /TR: the paths carry spaces and quotes, which PowerShell 5.1 mangles
# on the way to a native command. It also lets the task skip a run while the last one is still going.
param(
    [string]$Outside = "",
    [switch]$RunWhenLoggedOff
)

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\pythonw.exe"   # pythonw: no console window flashes every 5 minutes
if (-not (Test-Path $python)) { Write-Error "Not found: $python. Run scripts\setup.ps1 first."; exit 1 }
$script = Join-Path $root "scripts\office_alarm.py"
if ($Outside -and $Outside -notmatch '^[A-Za-z0-9.-]+(:[0-9]+)?$') {
    Write-Error "-Outside takes a host name with an optional port, like dilshan.example.ts.net:8443"; exit 1
}
$name = if ($Outside) { "ARVEX office alarm (outside)" } else { "ARVEX office alarm" }
$arguments = "`"$script`""
if ($Outside) { $arguments += " --outside $Outside" }

$action = New-ScheduledTaskAction -Execute $python -Argument $arguments -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$task = @{ TaskName = $name; Action = $action; Trigger = $trigger; Settings = $settings; Force = $true }
if ($RunWhenLoggedOff) {
    $cred = Get-Credential -UserName $env:USERNAME -Message "Password for the task to run while you are signed out"
    if (-not $cred) { Write-Error "No password given; not registered."; exit 1 }
    $task.User = $cred.UserName
    $task.Password = $cred.GetNetworkCredential().Password
}
try {
    Register-ScheduledTask @task | Out-Null
} catch {
    Write-Error "Register-ScheduledTask failed: $($_.Exception.Message)"; exit 1
}
Write-Host "Registered '$name': every 5 minutes. Try it now:  Start-ScheduledTask -TaskName `"$name`""

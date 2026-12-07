# Registers the merge queue (scripts/merge_queue.py, #1476) as a Windows scheduled task that runs every 5 minutes.
# Read the pre-flight in docs/office-runbook.md ("Merge queue") first: the old merge helper and merge_watch must be
# stopped, or two things merge at once. Run it once, in PowerShell from the ARVEX folder, as the account that owns
# the queue's clone and its git credentials:
#
#   powershell -ExecutionPolicy Bypass -File scripts\install-merge-queue.ps1
#
# Add -RunWhenLoggedOff to keep it running after you sign out (Windows asks for your password once).
# Stop it:    Disable-ScheduledTask -TaskName "ARVEX merge queue"   (or ARVEX_MERGE_QUEUE=off in .env)
# Remove it:  Unregister-ScheduledTask -TaskName "ARVEX merge queue" -Confirm:$false
param(
    [switch]$RunWhenLoggedOff
)

$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root ".venv\Scripts\pythonw.exe"   # pythonw: no console window flashes every 5 minutes
if (-not (Test-Path $python)) { Write-Error "Not found: $python. Run scripts\setup.ps1 first."; exit 1 }
$script = Join-Path $root "scripts\merge_queue.py"
$name = "ARVEX merge queue"

$action = New-ScheduledTaskAction -Execute $python -Argument "`"$script`"" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5)
# IgnoreNew: a tick still running when the next is due is left alone (the lock file is the second guard).
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 4) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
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
Write-Host "Registered '$name': every 5 minutes. Try it first:  .venv\Scripts\python.exe scripts\merge_queue.py --dry-run"

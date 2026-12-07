# Keeps this laptop's Claude Remote Control session warm (#1121). Registers two scheduled tasks with fixed names:
#   "ARVEX RC session"    runs `claude remote-control --continue` in the ARVEX folder (plain `claude remote-control`
#                         if that exits with an error), in a minimised window, for as long as it runs
#   "ARVEX RC keep-warm"  runs scripts\rc_keepwarm.py every minute: starts the session task when it isn't running
#                         and writes data\rc_heartbeat.json
# Both skip a start while one is still running, so two never run at once. Dilshan runs this himself, once per laptop,
# in PowerShell from the ARVEX folder, signed in as himself (the Claude login lives in his profile):
#
#   powershell -ExecutionPolicy Bypass -File scripts\install-rc-keepwarm.ps1
#
# First, once per laptop, run `claude remote-control` by hand in the ARVEX folder (not the home folder) and answer
# the workspace trust and "Enable Remote Control?" questions: a task has no console to answer them in.
# Off for a while: ARVEX_RC_KEEPWARM=off in .env, or say "ARVEX, stop keeping the laptop warm".
# Remove: Unregister-ScheduledTask -TaskName "ARVEX RC keep-warm" -Confirm:$false
#         Unregister-ScheduledTask -TaskName "ARVEX RC session" -Confirm:$false
#
# It also adds the timing hooks (scripts\rc_timing_hook.py: a local log line per prompt taken and, as a Stop hook, per
# reply finished, never the prompt) to .claude\settings.local.json in the ARVEX folder (#1835). An existing file is
# merged by scripts\rc_hook_settings.py: only missing hook entries are added, the rest is kept, and a .bak is made first.
# Keep-warm reads those lines to end and start a session that has been idle too long (ARVEX_RC_IDLE_MIN, default 40).

$root = Split-Path -Parent $PSScriptRoot
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"   # pythonw: no console window flashes every minute
if (-not (Test-Path $pythonw)) { Write-Error "Not found: $pythonw. Run scripts\setup.ps1 first."; exit 1 }
if ($env:COMPUTERNAME -notin @("DILSHAN", "PRIVATE")) { Write-Error "This PC is $env:COMPUTERNAME, not DILSHAN or PRIVATE."; exit 1 }
if (-not (Get-Command claude -ErrorAction SilentlyContinue)) { Write-Error "Claude Code (claude) isn't on PATH."; exit 1 }

$session = "ARVEX RC session"
$keepwarm = "ARVEX RC keep-warm"
$claude = 'claude remote-control --continue; if ($LASTEXITCODE -ne 0) { claude remote-control }'
$sessionAction = New-ScheduledTaskAction -Execute "powershell.exe" -WorkingDirectory $root `
    -Argument "-NoProfile -WindowStyle Minimized -Command `"$claude`""
$sessionSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

$script = Join-Path $root "scripts\rc_keepwarm.py"
$checkAction = New-ScheduledTaskAction -Execute $pythonw -Argument "`"$script`"" -WorkingDirectory $root
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1)
$checkSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
try {
    Register-ScheduledTask -TaskName $session -Action $sessionAction -Settings $sessionSettings -Force | Out-Null
    Register-ScheduledTask -TaskName $keepwarm -Action $checkAction -Trigger $trigger -Settings $checkSettings -Force | Out-Null
} catch {
    Write-Error "Register-ScheduledTask failed: $($_.Exception.Message)"; exit 1
}
Write-Host "Registered '$session' and '$keepwarm' (every minute)."

$python = Join-Path $root ".venv\Scripts\python.exe"   # python, not pythonw: it prints what it did
$hook = Join-Path $root "scripts\rc_timing_hook.py"
$merge = Join-Path $root "scripts\rc_hook_settings.py"
$local = Join-Path $root ".claude\settings.local.json"
& $python $merge $local $pythonw $hook
if ($LASTEXITCODE -ne 0) { Write-Warning "The timing hooks weren't added; keep-warm only restarts a session that is gone." }
Write-Host "Try it now:  python scripts\rc_keepwarm.py --dry-run"

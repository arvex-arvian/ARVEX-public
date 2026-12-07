# Gitea and HQ before the job runners (#1570, item 2). Windows gives CPU to the Gitea service and the HQ web server
# (serve.py on port 8770, launcher and child) at AboveNormal, and to the act_runner processes at BelowNormal.
# Run as administrator, from C:\gitea\office-tools (copy it there first: that folder is writable by admins only):
#
#   powershell -ExecutionPolicy Bypass -File C:\gitea\office-tools\office-priority.ps1 -WhatIf    # shows, changes nothing
#   powershell -ExecutionPolicy Bypass -File C:\gitea\office-tools\office-priority.ps1 -Install   # once, one UAC Yes
#   powershell -ExecutionPolicy Bypass -File C:\gitea\office-tools\office-priority.ps1 -Undo      # everything back
#
# -Install registers "ARVEX office priority" (SYSTEM, every 10 minutes), so a restarted Gitea, HQ or runner gets its
# class back within 10 minutes. It also sets the Task Scheduler priority of "ARVEX office web" to 3 (AboveNormal) and of
# "ARVEX runner*" to 7 (BelowNormal), so a process those tasks start begins at the right class.
# One line per target: "ok:", "changed:", "whatif:", "missing:" or "failed:" <group> <name> pid=<n> <old> -> <new>.
# It only changes priority classes and task priorities: it never stops, kills or restarts a process, service or task,
# and never touches the WSL VM (job containers are capped by the WSL limits in #1451, not by Windows priority).
# Never High or RealTime: AboveNormal still leaves the desktop and ARVEX itself responsive.
param([switch]$WhatIf, [switch]$Undo, [switch]$Install)
$ErrorActionPreference = "Stop"

$Tools = "C:\gitea\office-tools"
$TaskName = "ARVEX office priority"
$WebTask = "ARVEX office web"
$HqPort = 8770                                                 # serve.py listens on 127.0.0.1:8770
$BeforeFile = Join-Path $PSScriptRoot "priority-before.json"   # task priorities as they were, for -Undo
$LastFile = Join-Path $PSScriptRoot "office-priority-last.txt" # the last run's lines, for "is it working?"
$Up, $Down = "AboveNormal", "BelowNormal"
$WebPriority, $RunnerPriority = 3, 7                           # Task Scheduler: 2-3 AboveNormal, 7-8 BelowNormal
$script:Lines = @()

$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Error "Run this as administrator."; exit 1 }
if ($Install -and ($WhatIf -or $Undo)) { Write-Error "-Install goes alone."; exit 1 }
# Its saved files live next to it, so every run that changes something uses the one admin-only copy.
if (-not $WhatIf -and $PSScriptRoot -ne $Tools) { Write-Error "Copy this file to $Tools and run it from there."; exit 1 }

$script:Failed = $false
function Say($what, $text) {
    $line = "${what}: $text"; $script:Lines += $line; Write-Host $line
    if ($what -eq "failed") { $script:Failed = $true }
}

# The processes of each group, as PIDs. Gitea by its service, HQ by the python that listens on its port plus the
# python launcher that started it (serve.py in its command line), so ARVEX's own pythonw is never touched. Every
# act_runner on this PC is an office runner (runner_windows.find_pid).
function Find-Group($group) {
    try {
        switch ($group) {
            "gitea" {
                $s = Get-CimInstance Win32_Service -Filter "Name='gitea'" -ErrorAction SilentlyContinue
                if ($s -and $s.ProcessId) { return @([int]$s.ProcessId) }
                return @()
            }
            "hq" {
                $ids = @()
                $owners = @(Get-NetTCPConnection -LocalPort $HqPort -State Listen -ErrorAction SilentlyContinue |
                    ForEach-Object { [int]$_.OwningProcess } | Select-Object -Unique)
                foreach ($o in $owners) {
                    $p = Get-CimInstance Win32_Process -Filter "ProcessId=$o"
                    if (-not $p -or $p.Name -notlike "python*") { continue }
                    $ids += $o
                    $up = Get-CimInstance Win32_Process -Filter "ProcessId=$([int]$p.ParentProcessId)"
                    if ($up -and $up.Name -like "python*" -and $up.CommandLine -like "*serve.py*") { $ids += [int]$up.ProcessId }
                }
                return $ids
            }
            "runner" {
                return @(Get-CimInstance Win32_Process -Filter "Name like '%act_runner%' or Name like '%gitea-runner%'" |
                    ForEach-Object { [int]$_.ProcessId })
            }
        }
    } catch { Say "failed" "${group}: can't list its processes ($($_.Exception.Message))" }
    return @()
}

function Set-Class($group, $procId, $want) {
    $p = Get-Process -Id $procId -ErrorAction SilentlyContinue
    if (-not $p) { Say "missing" "$group pid=$procId (ended)"; return }
    try { $old = "$($p.PriorityClass)" } catch { Say "failed" "$group $($p.Name) pid=${procId}: can't read its priority"; return }
    $line = "$group $($p.Name) pid=$procId $old -> $want"
    if ($old -eq $want) { Say "ok" $line; return }
    if ($WhatIf) { Say "whatif" $line; return }
    try { $p.PriorityClass = $want; Say "changed" $line } catch { Say "failed" "$line ($($_.Exception.Message))" }
}

function Set-Group($group, $want) {
    $ids = @(Find-Group $group)
    if (-not $ids) { Say "missing" "$group (no process running)"; return }
    foreach ($i in $ids) { Set-Class $group $i $want }
}

function Load-Before {
    $b = @{}
    if (Test-Path $BeforeFile) {
        $j = Get-Content $BeforeFile -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($p in $j.PSObject.Properties) { $b[$p.Name] = $p.Value }
    }
    return $b
}

# Only root tasks named "ARVEX office web" or "ARVEX runner*": no other task is ever changed.
function Is-Ours($name) { $name -eq $WebTask -or $name -like "ARVEX runner*" }

function Set-TaskPriority($t, $want) {
    $line = "task '$($t.TaskName)' priority $($t.Settings.Priority) -> $want"
    if (-not (Is-Ours $t.TaskName)) { Say "failed" "$line (not a task this script changes)"; return }
    if ($t.Settings.Priority -eq $want) { Say "ok" $line; return }
    if ($WhatIf) { Say "whatif" $line; return }
    try {
        $b = Load-Before
        if (-not $b.ContainsKey($t.TaskName)) {   # the first saved value is kept, so -Undo goes back to the original
            $b[$t.TaskName] = [int]$t.Settings.Priority
            $b | ConvertTo-Json | Set-Content -Encoding UTF8 "$BeforeFile.tmp"   # a cut-off write never breaks it
            Move-Item -Force "$BeforeFile.tmp" $BeforeFile
        }
        # Read it again just before the write, so a task another guard disabled meanwhile is written back disabled.
        $now = Get-ScheduledTask -TaskName $t.TaskName -TaskPath "\"
        $now.Settings.Priority = $want
        $now | Set-ScheduledTask | Out-Null
        Say "changed" $line
    } catch { Say "failed" "$line ($($_.Exception.Message))" }
}

function Our-Tasks {
    $web = @(Get-ScheduledTask -TaskName $WebTask -TaskPath "\" -ErrorAction SilentlyContinue)
    $runners = @(Get-ScheduledTask -TaskName "ARVEX runner*" -TaskPath "\" -ErrorAction SilentlyContinue)
    if (-not $web) { Say "missing" "task '$WebTask'" }
    if (-not $runners) { Say "missing" "task 'ARVEX runner*'" }
    return @{ web = $web; runners = $runners }
}

# SYSTEM runs this file every 10 minutes, so a copy another account can change would run with full rights: the same
# check as install-as-admin.ps1. Everyone, Authenticated Users and Users must not write, delete or re-permission it.
function Assert-AdminOnly($paths) {
    $open = @("S-1-1-0", "S-1-5-11", "S-1-5-32-545")
    $writeMask = 0x500D0006
    foreach ($f in $paths) {
        foreach ($ace in (Get-Acl $f).Access) {
            try { $sid = $ace.IdentityReference.Translate([Security.Principal.SecurityIdentifier]).Value } catch { $sid = "" }
            if ($ace.AccessControlType -eq "Allow" -and $open -contains $sid -and ([int64]$ace.FileSystemRights -band $writeMask)) {
                throw "$f can be changed by $($ace.IdentityReference), and SYSTEM would run it. Fix the rights on $Tools first."
            }
        }
    }
}

if ($Undo) {
    if (Get-ScheduledTask -TaskName $TaskName -TaskPath "\" -ErrorAction SilentlyContinue) {
        if ($WhatIf) { Say "whatif" "task '$TaskName' removed" } else {
            Unregister-ScheduledTask -TaskName $TaskName -TaskPath "\" -Confirm:$false; Say "changed" "task '$TaskName' removed"
        }
    } else { Say "ok" "task '$TaskName' not installed" }
    foreach ($g in @("gitea", "hq", "runner")) { Set-Group $g "Normal" }
    $b = Load-Before
    $tasks = Our-Tasks
    foreach ($t in @($tasks.web) + @($tasks.runners)) {
        if (-not $b.ContainsKey($t.TaskName)) { Say "ok" "task '$($t.TaskName)' priority $($t.Settings.Priority) (not changed by this script)"; continue }
        $old = $b[$t.TaskName] -as [int]
        if ($null -eq $old -or $old -lt 4 -or $old -gt 10) { Say "failed" "task '$($t.TaskName)': saved priority '$($b[$t.TaskName])' is not 4-10, not put back"; continue }
        Set-TaskPriority $t $old
    }
    # A task that wasn't put back keeps its saved value, so the next -Undo can still restore it.
    if (-not $WhatIf -and -not $script:Failed -and (Test-Path $BeforeFile)) {
        Rename-Item $BeforeFile ("priority-before.undone-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".json")
    }
    exit 0
}

if ($Install) {
    $self = Join-Path $Tools "office-priority.ps1"
    Assert-AdminOnly @($Tools, $self)
    $act = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$self`""
    $trg = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 10)
    $set = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5) `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    Register-ScheduledTask -TaskName $TaskName -TaskPath "\" -Action $act -Trigger $trg -Settings $set -User "SYSTEM" -RunLevel Highest -Force | Out-Null
    Say "changed" "task '$TaskName' runs this every 10 minutes as SYSTEM"
}

Set-Group "gitea" $Up
Set-Group "hq" $Up
Set-Group "runner" $Down
$tasks = Our-Tasks
foreach ($t in @($tasks.web)) { Set-TaskPriority $t $WebPriority }
foreach ($t in @($tasks.runners)) { Set-TaskPriority $t $RunnerPriority }
if (-not $WhatIf) { $script:Lines | Set-Content -Encoding UTF8 $LastFile }

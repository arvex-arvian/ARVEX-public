# Makes every office piece on this laptop start again by itself after a reboot (#1519). See docs/office/boot-inventory.md.
# Dilshan runs it himself, as administrator, from the ARVEX folder, once per laptop (office PC first):
#
#   powershell -ExecutionPolicy Bypass -File scripts\office-pc\install-boot.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\office-pc\install-boot.ps1 -Undo     # puts the old settings back
#
# Safe to run twice: it prints "ok:" for what is already set, "changed:" for what it set, "MANUAL:" for what it can't
# set. Before the first change to a piece it saves that piece's old settings in data\boot-setup-before.json (the first
# saved copy is kept). It never takes, prints or writes a token, and never reboots or starts anything.
# Register-ScheduledTask/Set-ScheduledTask rather than schtasks: PowerShell 5.1 mangles quotes for native commands.
param([ValidateSet("office", "private")] [string]$Laptop = "", [switch]$Undo)
$ErrorActionPreference = "Stop"

$me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Write-Error "Run this as administrator."; exit 1 }
if (-not $Laptop) {
    $Laptop = @{ DILSHAN = "office"; PRIVATE = "private" }[$env:COMPUTERNAME]
    if (-not $Laptop) { Write-Error "This PC is $env:COMPUTERNAME: pass -Laptop office or -Laptop private."; exit 1 }
}
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)   # the ARVEX folder
$data = Join-Path $root "data"
$beforeFile = Join-Path $data "boot-setup-before.json"
$checkTask = "ARVEX boot check"
# The TASK_RAN pieces of boot_pieces.py for each laptop (a test keeps the two equal). Optional: may not be installed.
$userTasks = @{
    office = @("ARVEX delivery lead", "ARVEX HQ refresh", "ARVEX bug watch feed", "ARVEX office alarm", "ARVEX merge queue")
    private = @("ARVEX office alarm (outside)", "ARVEX heartbeat watch")
}[$Laptop]
$optionalTasks = @("ARVEX RC keep-warm")
$link = Join-Path ([Environment]::GetFolderPath("Startup")) "ARVEX Claude app.lnk"
$claudeApp = "shell:AppsFolder\Claude_pzs8sxrjxfjjc!Claude"   # as claude_app_guard.py starts it

function Say($what, $text) { Write-Host "${what}: $text" }
function Load-Before {
    $b = @{ tasks = @{}; new_tasks = @(); gitea_start = $null; gitea_failure = $false; link = $false }
    if (Test-Path $beforeFile) {
        $j = Get-Content $beforeFile -Raw -Encoding UTF8 | ConvertFrom-Json
        foreach ($p in $j.tasks.PSObject.Properties) { $b.tasks[$p.Name] = $p.Value }
        $b.new_tasks = @($j.new_tasks); $b.gitea_start = $j.gitea_start
        $b.gitea_failure = [bool]$j.gitea_failure; $b.link = [bool]$j.link
    }
    return $b
}
function Save-Before($b) {
    New-Item -ItemType Directory -Force $data | Out-Null
    $b | ConvertTo-Json -Depth 4 | Set-Content -Encoding UTF8 $beforeFile
}
function Keep-Task($b, $t) {   # the task as it was, before this script's first change to it
    $key = $t.TaskPath + $t.TaskName
    if (-not $b.tasks.ContainsKey($key)) { $b.tasks[$key] = (Export-ScheduledTask -TaskName $t.TaskName -TaskPath $t.TaskPath); Save-Before $b }
}
function Has-Trigger($t, $class) { @($t.Triggers | Where-Object { $_.CimClass.CimClassName -eq $class }).Count -gt 0 }
# sc.exe is a native command: a failure doesn't throw, so its exit code decides between "changed:" and "MANUAL:".
function Sc-Said($ok, $text) { if ($LASTEXITCODE -eq 0) { Say "changed" $ok } else { Say "MANUAL" "${text}: sc.exe exit $LASTEXITCODE" } }
# Only tasks this script changes are ever put back: the saved file sits in the user-writable data folder.
function Is-Ours($key) {
    $i = $key.LastIndexOf("\"); $name = $key.Substring($i + 1)
    $key.Substring(0, $i + 1) -eq "\" -and ($name -like "ARVEX runner*" -or $userTasks -contains $name -or $optionalTasks -contains $name)
}

if ($Undo) {
    if (-not (Test-Path $beforeFile)) { Say "ok" "nothing to undo ($beforeFile not found)"; exit 0 }
    $b = Load-Before
    foreach ($key in $b.tasks.Keys) {
        if (-not (Is-Ours $key)) { Say "MANUAL" "$key is not a task this script changes: not put back"; continue }
        $i = $key.LastIndexOf("\")
        try {
            Register-ScheduledTask -Xml $b.tasks[$key] -TaskName $key.Substring($i + 1) -TaskPath $key.Substring(0, $i + 1) -Force | Out-Null
            Say "changed" "$key put back"
        } catch { Say "MANUAL" "${key}: not put back ($($_.Exception.Message))" }
    }
    foreach ($n in $b.new_tasks) { if ($n -eq $checkTask) { Unregister-ScheduledTask -TaskName $n -Confirm:$false -ErrorAction SilentlyContinue; Say "changed" "$n removed" } }
    if ($b.gitea_start -in @("demand", "disabled")) { sc.exe config gitea start= $b.gitea_start | Out-Null; Sc-Said "gitea start type put back to $($b.gitea_start)" "gitea start type" }
    if ($b.gitea_failure) { cmd.exe /c 'sc.exe failure gitea reset= 0 actions= ""' | Out-Null; Sc-Said "gitea restart-on-failure removed" "gitea restart-on-failure" }
    if ($b.link -and (Test-Path $link)) { Remove-Item $link; Say "changed" "Claude app Startup shortcut removed" }
    Rename-Item $beforeFile ("boot-setup-before.undone-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".json")
    exit 0
}

$b = Load-Before

# Runners: SYSTEM tasks, at startup + 2 minutes (Docker answers first; docker_guard stays the backstop),
# restart 3 times 1 minute apart. 3, not 999: a broken runner stops retrying and stays visible.
$runners = @(Get-ScheduledTask -TaskName "ARVEX runner*" -ErrorAction SilentlyContinue)
if (-not $runners) { Say "MANUAL" "no 'ARVEX runner*' task on this laptop: run scripts\gitea\join-runner.ps1 first" }
foreach ($t in $runners) {
    $boot = @($t.Triggers | Where-Object { $_.CimClass.CimClassName -eq "MSFT_TaskBootTrigger" })
    $s = $t.Settings
    if ($boot.Count -gt 0 -and $boot[0].Delay -eq "PT2M" -and $s.RestartCount -eq 3 -and $s.RestartInterval -eq "PT1M") {
        Say "ok" "$($t.TaskName): at startup + 2 min, restart 3 times 1 min apart"; continue
    }
    # Each piece on its own: one that Windows refuses (a task saved with a password) is MANUAL, the rest still run.
    try {
        Keep-Task $b $t
        if ($boot.Count -gt 0) { $boot[0].Delay = "PT2M" } else {
            $trg = New-ScheduledTaskTrigger -AtStartup; $trg.Delay = "PT2M"; $t.Triggers = @($t.Triggers) + $trg
        }
        $s.RestartCount = 3; $s.RestartInterval = "PT1M"; $s.StartWhenAvailable = $true
        $t | Set-ScheduledTask | Out-Null
        Say "changed" "$($t.TaskName): at startup + 2 min, restart 3 times 1 min apart"
    } catch { Say "MANUAL" "$($t.TaskName): not changed ($($_.Exception.Message))" }
}

# The Delivery Lead, HQ refresh, watch feed, office alarm, merge queue, heartbeat watch and RC keep-warm: as Dilshan,
# also at sign-in, and a missed run runs when it can.
foreach ($n in @($userTasks) + $optionalTasks) {
    $t = Get-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $t -and $optionalTasks -contains $n) { Say "ok" "${n}: not installed on this laptop"; continue }
    if (-not $t) { Say "MANUAL" "task '$n' not found: create it as in docs\office\boot-inventory.md"; continue }
    if ((Has-Trigger $t "MSFT_TaskLogonTrigger") -and $t.Settings.StartWhenAvailable) { Say "ok" "${n}: runs at sign-in"; continue }
    try {
        Keep-Task $b $t
        if (-not (Has-Trigger $t "MSFT_TaskLogonTrigger")) { $t.Triggers = @($t.Triggers) + (New-ScheduledTaskTrigger -AtLogOn -User $t.Principal.UserId) }
        $t.Settings.StartWhenAvailable = $true
        $t | Set-ScheduledTask | Out-Null
        Say "changed" "${n}: runs at sign-in"
    } catch { Say "MANUAL" "${n}: not changed ($($_.Exception.Message)); add an 'At log on' trigger in Task Scheduler" }
}

# Gitea (office): delayed automatic start, restarts on failure, as scripts\gitea\install-as-admin.ps1 sets it.
if ($Laptop -eq "office") {
    $svc = Get-CimInstance Win32_Service -Filter "Name='gitea'" -ErrorAction SilentlyContinue
    if (-not $svc) { Say "MANUAL" "no gitea service: run scripts\gitea\RUN-ME-AS-ADMIN.bat" } else {
        if ($svc.StartMode -eq "Auto") { Say "ok" "gitea starts with Windows" } else {
            if (-not $b.gitea_start) { $b.gitea_start = @{ Manual = "demand"; Disabled = "disabled" }[$svc.StartMode]; Save-Before $b }
            sc.exe config gitea start= delayed-auto | Out-Null; Sc-Said "gitea starts with Windows (delayed)" "gitea start type"
        }
        if ((sc.exe qfailure gitea | Out-String) -match "RESTART") { Say "ok" "gitea restarts on failure" } else {
            $b.gitea_failure = $true; Save-Before $b
            sc.exe failure gitea reset= 86400 actions= restart/10000/restart/30000/restart/60000 | Out-Null
            Sc-Said "gitea restarts on failure" "gitea restart-on-failure"
        }
    }
}

# Docker Desktop: its own "start when you sign in" setting. Read only; this script never edits Docker's files.
$auto = $null
foreach ($f in @("settings-store.json", "settings.json")) {
    $p = Join-Path $env:APPDATA "Docker\$f"
    if ($null -eq $auto -and (Test-Path $p)) {
        try { $j = Get-Content $p -Raw -Encoding UTF8 | ConvertFrom-Json; $auto = [bool]($j.AutoStart -or $j.autoStart) } catch { $auto = $null }
    }
}
if ($auto) { Say "ok" "Docker Desktop starts at sign-in" } else {
    Say "MANUAL" "Docker Desktop > Settings > General > tick 'Start Docker Desktop when you sign in to your computer'"
}

# The Claude app: a Startup shortcut, unless one (or the app's own sign-in entry) is already there.
$run = Get-ItemProperty "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run" -ErrorAction SilentlyContinue
$hasRun = $run -and @($run.PSObject.Properties | Where-Object { "$($_.Value)" -like "*Claude*" }).Count -gt 0
$hasLink = @(Get-ChildItem ([Environment]::GetFolderPath("Startup")) -Filter "*Claude*.lnk" -ErrorAction SilentlyContinue).Count -gt 0
if ($hasRun -or $hasLink) { Say "ok" "the Claude app starts at sign-in" } else {
    try {
        $b.link = $true; Save-Before $b
        $sc = (New-Object -ComObject WScript.Shell).CreateShortcut($link)
        $sc.TargetPath = "explorer.exe"; $sc.Arguments = $claudeApp; $sc.Save()
        Say "changed" "the Claude app starts at sign-in (Startup shortcut)"
    } catch { Say "MANUAL" "the Claude app: no Startup shortcut ($($_.Exception.Message))" }
}

# The boot check itself: 10 minutes after sign-in, read-only, so "did the office come back?" has an answer.
# Not as administrator: it runs from this user-writable folder, so elevating it would let any program running as
# Dilshan gain administrator rights at the next sign-in. The runners are then unchecked (the alarm watches them).
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$check = Join-Path $PSScriptRoot "boot_check.py"
$arguments = "`"$check`" --laptop $Laptop --state `"$data`""
$old = Get-ScheduledTask -TaskName $checkTask -ErrorAction SilentlyContinue
if (-not (Test-Path $pythonw)) { Say "MANUAL" "$pythonw not found: run scripts\setup.ps1, then this again" }
elseif ($old -and $old.Actions[0].Arguments -eq $arguments -and $old.Principal.RunLevel -eq "Limited") { Say "ok" "$checkTask runs 10 min after sign-in" } else {
    try {
        if (-not $old -and $b.new_tasks -notcontains $checkTask) { $b.new_tasks = @($b.new_tasks) + $checkTask; Save-Before $b }
        $trg = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"; $trg.Delay = "PT10M"
        $who = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
        $set = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -AllowStartIfOnBatteries
        $act = New-ScheduledTaskAction -Execute $pythonw -Argument $arguments -WorkingDirectory $PSScriptRoot
        Register-ScheduledTask -TaskName $checkTask -Action $act -Trigger $trg -Principal $who -Settings $set -Force | Out-Null
        Say "changed" "$checkTask runs 10 min after sign-in (not elevated, read-only)"
    } catch { Say "MANUAL" "${checkTask}: not registered ($($_.Exception.Message))" }
}
Write-Host "Done. After a reboot and sign-in, check (as administrator) with: .venv\Scripts\python scripts\office-pc\boot_check.py --laptop $Laptop --state data"

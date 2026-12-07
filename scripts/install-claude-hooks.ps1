#requires -Version 7
# Adds ARVEX's Claude Code hooks (Stop and Notification) to your Claude Code user settings (#65).
# Shows what it will add, asks first, backs the settings file up, merges (keeps your own hooks) and can be run
# twice without adding anything twice. The token is NOT written into the settings.
#   .\scripts\install-claude-hooks.ps1            add the hooks
#   .\scripts\install-claude-hooks.ps1 -Remove    take out only ARVEX's hooks
param([switch]$Remove, [string]$Settings = (Join-Path $env:USERPROFILE ".claude\settings.json"))

$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo ".venv\Scripts\python.exe"
$hook = Join-Path $repo "scripts\claude_hook.py"
$marker = "claude_hook.py"
$command = "`"$python`" `"$hook`""

if (-not $Remove -and -not (Test-Path $python)) { throw "Can't find $python. Run scripts\setup.ps1 first." }

$root = [ordered]@{}
if (Test-Path $Settings) {
    try { $root = Get-Content $Settings -Raw -Encoding UTF8 | ConvertFrom-Json -AsHashtable }
    catch { throw "Can't read $Settings as JSON, so I changed nothing: $($_.Exception.Message)" }
    if ($null -eq $root) { $root = [ordered]@{} }
}
if (-not $root.Contains("hooks") -or $null -eq $root["hooks"]) { $root["hooks"] = [ordered]@{} }

function Test-Ours($group) {
    foreach ($h in @($group["hooks"])) { if ("$($h['command'])" -like "*$marker*") { return $true } }
    return $false
}

$wanted = [ordered]@{
    "Stop" = $null
    "Notification" = "permission_prompt|idle_prompt|elicitation_dialog"
}
$changed = @()
foreach ($event in $wanted.Keys) {
    $groups = @($root["hooks"][$event] | Where-Object { $null -ne $_ })
    $ours = @($groups | Where-Object { Test-Ours $_ })
    if ($Remove) {
        if ($ours.Count -gt 0) {
            $root["hooks"][$event] = @($groups | Where-Object { -not (Test-Ours $_) })
            if ($root["hooks"][$event].Count -eq 0) { $root["hooks"].Remove($event) }
            $changed += "remove $event"
        }
    } elseif ($ours.Count -eq 0) {
        $group = [ordered]@{ hooks = @([ordered]@{ type = "command"; command = $command; async = $true; timeout = 5 }) }
        if ($wanted[$event]) { $group = [ordered]@{ matcher = $wanted[$event]; hooks = $group.hooks } }
        $root["hooks"][$event] = @($groups) + @($group)
        $changed += "add $event"
    }
}

if ($changed.Count -eq 0) { Write-Host "Nothing to do: $Settings already $(if ($Remove) {'has no ARVEX hooks'} else {'has the ARVEX hooks'})."; return }
Write-Host "Settings file: $Settings"
Write-Host "Changes: $($changed -join ', ')"
if (-not $Remove) { Write-Host "Each runs: $command  (async, 5 s timeout; sends only the event and the folder name to 127.0.0.1)" }
if ((Read-Host "Write these changes? (y/N)") -notmatch '^[yY]') { Write-Host "Nothing written."; return }

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Settings) | Out-Null
if (Test-Path $Settings) {
    $backup = "$Settings.arvex-backup-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
    Copy-Item $Settings $backup
    Write-Host "Backed up to $backup"
}
$json = $root | ConvertTo-Json -Depth 20
[IO.File]::WriteAllText($Settings, $json, (New-Object System.Text.UTF8Encoding($false)))  # UTF-8 without a BOM
Write-Host "Done."

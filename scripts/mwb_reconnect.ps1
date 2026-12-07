# Mouse Without Borders reconnect check (#1875). Runs once, a minute after sign-in (task "ARVEX MouseWithoutBorders
# Reconnect", registered by scripts\install-mwb.ps1): if no connection on port 15100 or 15101 is ESTABLISHED,
# restart PowerToys once and log what happened to data\mwb_reconnect.log. No retry loop, and it always exits 0 so
# the task reports success when the check itself ran.

$root = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $root "data"
$log = Join-Path $logDir "mwb_reconnect.log"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

function Write-Outcome([string]$text) {
    try { Add-Content -Path $log -Value ("{0:yyyy-MM-dd HH:mm:ss} {1} {2}" -f (Get-Date), $env:COMPUTERNAME, $text) } catch { }
}

function Test-Linked {
    $links = Get-NetTCPConnection -State Established -ErrorAction SilentlyContinue |
        Where-Object { $_.LocalPort -in 15100, 15101 -or $_.RemotePort -in 15100, 15101 }
    return [bool]$links
}

function Find-PowerToys {
    $candidates = @(
        (Join-Path $env:LOCALAPPDATA "PowerToys\PowerToys.exe"),
        (Join-Path $env:ProgramFiles "PowerToys\PowerToys.exe")
    )
    return $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
}

try {
    if (Test-Linked) { Write-Outcome "linked, nothing to do"; exit 0 }
    $exe = Find-PowerToys
    if (-not $exe) { Write-Outcome "not linked, PowerToys.exe not found"; exit 0 }
    Get-Process -Name "PowerToys","PowerToys.MouseWithoutBorders","PowerToys.MouseWithoutBordersHelper","PowerToys.MouseWithoutBordersService" -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 3
    Start-Process -FilePath $exe
    Write-Outcome "not linked, restarted PowerToys once"
} catch {
    Write-Outcome "check failed: $($_.Exception.GetType().Name)"
}
exit 0

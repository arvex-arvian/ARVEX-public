# Helpers for restore.ps1 (#1030), dot-sourced from the same folder (#1776: moved out to keep it under 200 lines).
# They read restore.ps1's $script:Py, $Helper and $Stamp when called.
function Update-Path {
  $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
}
function Install-Missing([string]$Name, [string]$WingetId) {
  if (Get-Command $Name -ErrorAction SilentlyContinue) { return }
  Write-Host "  Installing $Name (winget) ..."
  winget install -e --id $WingetId --scope user --accept-package-agreements --accept-source-agreements | Out-Host
  Update-Path
  if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
    winget install -e --id $WingetId --accept-package-agreements --accept-source-agreements | Out-Host
    Update-Path
  }
  if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) { throw "$Name didn't install. Close this window and run RESTORE-ARVEX.bat again." }
}
function Find-Python {
  # The Store's python.exe placeholder isn't Python, so a command only counts when it really runs 3.10+.
  $ErrorActionPreference = "Continue"
  foreach ($c in @(@("py", "-3"), @("python"), @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe"))) {
    if (-not (Get-Command $c[0] -ErrorAction SilentlyContinue)) { continue }
    & $c[0] @($c | Select-Object -Skip 1) -c "import sys; sys.exit(sys.version_info < (3, 10))" *> $null
    if ($LASTEXITCODE -eq 0) { return , $c }
  }
  return $null
}
function Invoke-Helper {
  & $script:Py[0] @($script:Py | Select-Object -Skip 1) $Helper @args
}
function Restore-Item([string]$Src, [string]$Dst, [string]$What) {
  # Put one restored file or folder in place. Anything already there stays unless Dilshan says yes (then .bak).
  if (-not (Test-Path $Src)) { Write-Host "  $What : not in the backup, skipped"; return $false }
  if (Test-Path $Dst) {
    $answer = Read-Host "  $What already exists at $Dst. Replace it with the backup? A copy is kept as .bak-$Stamp (y/N)"
    if ($answer -notmatch '^(y|yes)$') { Write-Host "  $What : kept yours"; return $false }
    Move-Item $Dst "$Dst.bak-$Stamp"
  }
  New-Item -ItemType Directory -Force (Split-Path $Dst) | Out-Null
  Copy-Item -Recurse $Src $Dst
  Write-Host "  $What : restored"
  return $true
}

# Add this laptop as an ARVEX test runner for the Gitea office (the Gitea host itself too).
# Needs: Tailscale signed in to the same tailnet as the Gitea host, and Docker Desktop running.
# Usage (PowerShell as administrator):
#   .\join-runner.ps1 -Server https://<host>.<tailnet>.ts.net -Name PRIVATE -Capacity 2
# The host's Tailscale IP is looked up with `tailscale ip -4 <host>`; -ServerIp sets it by hand.
# The tailnet name and IP are private: keep them out of the repo (they live in C:\gitea-runner on each runner).
# It asks for a runner token: in Gitea open Site administration > Actions > Runners >
# "Create new runner" and paste the token it shows. Run it again with a new -Server to
# point the runner at a moved server: it registers again by itself.
# Where C:\gitea\office-tools\runner_start.py exists (DILSHAN), the task starts the runner through it, so a Docker
# guard pause holds against every trigger (#1687). To put it in front of a task that already exists, keeping its
# triggers, user and settings (nothing else is changed, no token is asked):
#   .\join-runner.ps1 -WrapOnly -TaskName "ARVEX runner 2"
# The wrapper runs with pythonw.exe and starts the runner with a hidden console, so no window pops up (#1867).
# Run the same line on a task already wrapped with python.exe to swap it to pythonw.exe; it takes effect from the
# task's next start, so a job running now is never cut off.
param(
  [string]$Server = "",
  [string]$ServerIp = "",
  [string]$Name = $env:COMPUTERNAME,
  [int]$Capacity = 2,
  [string]$Version = "5.2.3",
  [switch]$Reregister,
  [string]$TaskName = "ARVEX runner",
  [string]$Wrapper = "C:\gitea\office-tools\runner_start.py",
  [string]$Python = "",
  [switch]$WrapOnly
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

# pythonw.exe next to python.exe: no console window (#1867). Kept as it is when there is none.
function Get-WindowlessPython([string]$Py) {
  $w = Join-Path (Split-Path $Py) "pythonw.exe"
  if ($Py -like "*\python.exe" -and (Test-Path $w)) { return $w }
  return $Py
}

function Get-RunnerAction([string]$Exe, [string]$Arguments, [string]$Dir) {
  if (-not (Test-Path $Wrapper)) {
    Write-Host "No $Wrapper on this laptop, so the task starts the runner directly."
    return New-ScheduledTaskAction -Execute $Exe -Argument $Arguments -WorkingDirectory $Dir
  }
  $py = $Python
  if (-not $py) { $py = (Get-Command python.exe).Source }
  if ($py -like "*\WindowsApps\*") { throw "python.exe here is the Store shortcut. Pass -Python <full path to python.exe>." }
  $py = Get-WindowlessPython $py
  return New-ScheduledTaskAction -Execute $py -Argument "`"$Wrapper`" `"$Exe`" $Arguments" -WorkingDirectory $Dir
}

if ($WrapOnly) {
  $old = (Get-ScheduledTask -TaskName $TaskName).Actions[0]
  if ("$($old.Arguments)" -like "*runner_start.py*") {
    $py = $old.Execute.Trim('"')
    $quiet = Get-WindowlessPython $py
    if ($py -like "*\pythonw.exe") { Write-Host "'$TaskName' already starts through runner_start.py with no window."; exit 0 }
    if ($quiet -eq $py) {  # a bare python.exe or py.exe, or no pythonw.exe next to it: it still opens a window
      Write-Warning "'$TaskName' starts with $py and there is no pythonw.exe next to it, so it was left unchanged and still opens a window."
      exit 1
    }
    $dir = if ($old.WorkingDirectory) { $old.WorkingDirectory } else { Split-Path $Wrapper }
    $act = New-ScheduledTaskAction -Execute $quiet -Argument "$($old.Arguments)" -WorkingDirectory $dir
    Set-ScheduledTask -TaskName $TaskName -Action $act | Out-Null
    Write-Host "DONE: '$TaskName' now starts with pythonw.exe (no window), from its next start on." -ForegroundColor Green
    exit 0
  }
  if (-not (Test-Path $Wrapper)) { throw "Not found: $Wrapper. Copy scripts\office-pc there first." }
  $exe = $old.Execute.Trim('"')
  $dir = if ($old.WorkingDirectory) { $old.WorkingDirectory } else { Split-Path $exe }
  Set-ScheduledTask -TaskName $TaskName -Action (Get-RunnerAction $exe "$($old.Arguments)" $dir) | Out-Null
  Write-Host "DONE: '$TaskName' now starts through $Wrapper, from its next start on." -ForegroundColor Green
  exit 0
}
if (-not $Server) { throw "Pass -Server https://<host>.<tailnet>.ts.net (or -WrapOnly)." }
$Root = "C:\gitea-runner"
$Server = $Server.TrimEnd("/")
$ServerHost = ([Uri]$Server).Host
if (-not $ServerIp) {
  $ServerIp = (tailscale ip -4 $ServerHost | Select-Object -First 1)
  if ($LASTEXITCODE -ne 0 -or -not $ServerIp) { throw "Can't find $ServerHost on Tailscale. Is Tailscale signed in? Or pass -ServerIp <the host's Tailscale IP>." }
  $ServerIp = $ServerIp.Trim()
}
if ($ServerIp -notmatch '^\d{1,3}(\.\d{1,3}){3}$') { throw "-ServerIp must be an IPv4 address, not '$ServerIp'" }
New-Item -ItemType Directory -Force $Root, "$Root\cache" | Out-Null

Write-Host "1/4 Checking Tailscale and Docker..."
Invoke-WebRequest "$Server/user/login" -UseBasicParsing -TimeoutSec 20 | Out-Null
docker info --format "{{.ServerVersion}}" | Out-Null
if ($LASTEXITCODE -ne 0) { throw "Docker Desktop is not running. Start it and run this again." }

Write-Host "2/4 Downloading the runner $Version..."
$exe = "$Root\act_runner.exe"
$url = "https://dl.gitea.com/gitea-runner/$Version/gitea-runner-$Version-windows-amd64.exe"
$want = ((Invoke-WebRequest "$url.sha256" -UseBasicParsing).Content -split '\s')[0].ToUpper()
if (-not (Test-Path $exe) -or (Get-FileHash $exe).Hash -ne $want) {
  Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue | Stop-ScheduledTask
  Invoke-WebRequest $url -OutFile $exe
  if ((Get-FileHash $exe).Hash -ne $want) { Remove-Item $exe; throw "Download checksum did not match." }
}

Write-Host "3/4 Registering as '$Name' with $Capacity jobs at once..."
@"
log:
  level: info
runner:
  file: $($Root -replace '\\','/')/.runner
  capacity: $Capacity
  timeout: 2h
  labels:
    - "ubuntu-latest:docker://docker.gitea.com/runner-images:ubuntu-latest"
    - "ubuntu-24.04:docker://docker.gitea.com/runner-images:ubuntu-24.04"
    - "ubuntu-22.04:docker://docker.gitea.com/runner-images:ubuntu-22.04"
cache:
  enabled: true
  dir: $($Root -replace '\\','/')/cache
container:
  # Keep the runner image and the Python versions setup-python downloads between jobs (#990):
  # no re-pull of the image, and one shared tool cache volume instead of a fresh Python per job.
  force_pull: false
  options: --add-host=${ServerHost}:$ServerIp -v arvex-toolcache:/opt/hostedtoolcache
  valid_volumes:
    - arvex-toolcache
"@ | Set-Content -Encoding ASCII "$Root\config.yaml"
$state = "$Root\.runner"
if ((Test-Path $state) -and ($Reregister -or (Get-Content $state -Raw | ConvertFrom-Json).address.TrimEnd("/") -ne $Server)) {
  Remove-Item $state
}
if (-not (Test-Path $state)) {
  $tok = Read-Host "Paste the runner token from Gitea"
  & $exe register --no-interactive --config "$Root\config.yaml" --instance $Server --token $tok.Trim() --name $Name
  if ($LASTEXITCODE -ne 0 -or -not (Test-Path $state)) { throw "Registering failed. Check the token and try again." }
}

Write-Host "4/4 Starting the runner with Windows..."
$act = Get-RunnerAction $exe "daemon --config $Root\config.yaml" $Root
$trg = New-ScheduledTaskTrigger -AtStartup
$trg.Delay = "PT2M"
$set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -StartWhenAvailable
Register-ScheduledTask -TaskName $TaskName -Action $act -Trigger $trg -Settings $set -User "SYSTEM" -RunLevel Highest -Force | Out-Null
Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Start-ScheduledTask -TaskName $TaskName
Write-Host "DONE: '$Name' now takes test jobs. Remove it any time from Gitea > Site administration > Actions > Runners." -ForegroundColor Green

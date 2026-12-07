# First-time setup of the ARVEX code server (Gitea) in C:\gitea, no admin rights needed.
# Afterwards run RUN-ME-AS-ADMIN.bat once (service, admin login, runner, nightly backup).
#   .\install-gitea.ps1                                   (uses this laptop's Tailscale name)
#   .\install-gitea.ps1 -HostName <laptop>.<tailnet>.ts.net  (or set it by hand)
# The tailnet name is private: keep it out of the repo, in C:\gitea\custom\conf\app.ini only.
param(
  [string]$HostName = "",
  [string]$Version = "28.2.0",
  [string]$RunnerVersion = "5.2.3"
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
if (-not $HostName) {
  # This laptop's own Tailscale name (for example laptop.tailnet-name.ts.net), from the Tailscale client.
  $self = (tailscale status --self --json | ConvertFrom-Json).Self
  if ($LASTEXITCODE -ne 0 -or -not $self.DNSName) { throw "Tailscale is not signed in: start it, or pass -HostName <laptop>.<tailnet>.ts.net" }
  $HostName = $self.DNSName.TrimEnd(".")
}
if ($HostName -notmatch '^[a-z0-9-]+(\.[a-z0-9-]+)+$') { throw "-HostName must be a plain host name such as laptop.tailnet.ts.net, not '$HostName'" }
Write-Host "Gitea will answer at https://$HostName/"
$Root = "C:\gitea"
$Ini  = "$Root\custom\conf\app.ini"
New-Item -ItemType Directory -Force "$Root\custom\conf", "$Root\data", "$Root\repos", "$Root\backups", "$Root\log",
  "$Root\runner", "$Root\secrets", "$Root\setup", "$Root\tools" | Out-Null

function Get-Checked([string]$Url, [string]$Out) {
  $want = ((Invoke-WebRequest "$Url.sha256" -UseBasicParsing).Content -split '\s')[0].ToUpper()
  if ((Test-Path $Out) -and (Get-FileHash $Out).Hash -eq $want) { return }
  Invoke-WebRequest $Url -OutFile $Out
  if ((Get-FileHash $Out).Hash -ne $want) { Remove-Item $Out; throw "Checksum did not match for $Url" }
}
Write-Host "1/4 Downloading Gitea $Version and runner $RunnerVersion..."
Get-Checked "https://dl.gitea.com/gitea/$Version/gitea-$Version-windows-amd64.exe" "$Root\gitea.exe"
Get-Checked "https://dl.gitea.com/gitea-runner/$RunnerVersion/gitea-runner-$RunnerVersion-windows-amd64.exe" "$Root\act_runner.exe"

Write-Host "2/4 Writing settings (only this laptop and the Tailscale network can reach it)..."
if (-not (Test-Path $Ini)) {
  $secret = (& "$Root\gitea.exe" generate secret SECRET_KEY).Trim()
  $token  = (& "$Root\gitea.exe" generate secret INTERNAL_TOKEN).Trim()
  $jwt    = (& "$Root\gitea.exe" generate secret JWT_SECRET).Trim()
  @"
APP_NAME = ARVEX code
RUN_MODE = prod
WORK_PATH = C:/gitea

[server]
PROTOCOL = http
HTTP_ADDR = 127.0.0.1
HTTP_PORT = 3000
DOMAIN = $HostName
ROOT_URL = https://$HostName/
DISABLE_SSH = true
OFFLINE_MODE = true
LFS_START_SERVER = false

[database]
DB_TYPE = sqlite3
PATH = C:/gitea/data/gitea.db
SQLITE_JOURNAL_MODE = WAL

[repository]
ROOT = C:/gitea/repos
DEFAULT_BRANCH = main

[security]
INSTALL_LOCK = true
SECRET_KEY = $secret
INTERNAL_TOKEN = $token
MIN_PASSWORD_LENGTH = 14
PASSWORD_COMPLEXITY = lower,upper,digit

[oauth2]
JWT_SECRET = $jwt

[service]
DISABLE_REGISTRATION = true
REQUIRE_SIGNIN_VIEW = true
DEFAULT_KEEP_EMAIL_PRIVATE = true

[mailer]
ENABLED = false

[actions]
ENABLED = true
DEFAULT_ACTIONS_URL = github

[api]
MAX_RESPONSE_ITEMS = 100

[cron.update_checker]
ENABLED = false

[log]
ROOT_PATH = C:/gitea/log
MODE = file
LEVEL = Info
"@ | Set-Content -Encoding ASCII $Ini
}
& "$Root\gitea.exe" migrate --config $Ini | Out-Null

Write-Host "3/4 Creating the office robot account (arvex-bot) and its token..."
if (-not ((& "$Root\gitea.exe" admin user list --config $Ini) -match "arvex-bot")) {
  & "$Root\gitea.exe" admin user create --config $Ini --username arvex-bot --email arvex-bot@localhost.invalid --random-password --must-change-password=false | Out-Null
}
if (-not (Test-Path "$Root\secrets\bot-token.txt")) {
  $t = & "$Root\gitea.exe" admin user generate-access-token --config $Ini --username arvex-bot --token-name office `
    --scopes "write:repository,write:issue,write:organization,write:user,write:misc" --raw
  Set-Content -NoNewline -Encoding ASCII "$Root\secrets\bot-token.txt" ($t | Select-Object -Last 1).Trim()
}
icacls "$Root\secrets" /inheritance:r /grant:r "${env:USERNAME}:(OI)(CI)F" "SYSTEM:(OI)(CI)F" "Administrators:(OI)(CI)F" | Out-Null

Write-Host "4/4 Copying the admin step and backup script next to Gitea..."
Copy-Item "$PSScriptRoot\install-as-admin.ps1", "$PSScriptRoot\RUN-ME-AS-ADMIN.bat" "$Root\setup\" -Force
Copy-Item "$PSScriptRoot\backup.ps1", "$PSScriptRoot\backup-steps.ps1", "$PSScriptRoot\backup-push.ps1",
  "$PSScriptRoot\gitea-watchdog.ps1", "$PSScriptRoot\backup_private.py",
  "$PSScriptRoot\backup_common.py", "$PSScriptRoot\backup_night.py", "$PSScriptRoot\backup_restore.py" "$Root\" -Force
tailscale serve --bg --https=443 http://127.0.0.1:3000 | Out-Null
if ($LASTEXITCODE -ne 0) { throw "tailscale serve failed. Is Tailscale signed in?" }
Write-Host "DONE. Now double-click C:\gitea\setup\RUN-ME-AS-ADMIN.bat, then run join-runner.ps1 as administrator." -ForegroundColor Green

# One-time ARVEX setup for Windows. Run from the repo folder:
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
# The installer (#332) adds -InstallPython (get Python 3.12 with winget when none is installed)
# and -PauseOnError (keep the window open on a failure so the message can be read).
# -ChooseBrain asks "which brain should ARVEX use?" again (#47); a first setup asks it by itself.
# -Offline (the offline installer, #92) installs only from the offline\ folder next to scripts\: Python 3.12,
# the packages, Ollama and its model. No winget, no downloads. offline\ is deleted once it all worked.
param([switch]$InstallPython, [switch]$PauseOnError, [switch]$ChooseBrain, [switch]$Offline)
$ErrorActionPreference = "Stop"
trap {
    Write-Host $_ -ForegroundColor Red
    if ($PauseOnError) { Read-Host "Setup didn't finish. Press Enter to close" }
    exit 1
}
Set-Location (Split-Path $PSScriptRoot -Parent)
. (Join-Path $PSScriptRoot "setup-steps.ps1")  # New-ArvexVenv and Install-ArvexPackages

Write-Host "Creating virtual environment in .venv ..." -ForegroundColor Cyan
$needPython = "Python 3.10 or newer (3.12 recommended) is required. Install it from https://www.python.org/downloads/ and tick 'Add python.exe to PATH'."
$userPython = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
# A fresh PC has the Microsoft Store's python.exe placeholder on PATH. It isn't Python (it exits with 9009),
# so a command only counts when it really runs Python 3.10 or newer.
function Test-Python([string]$exe, [string[]]$pre = @()) {
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { return $false }
    $ErrorActionPreference = "Continue"
    & $exe @pre -c "import sys; sys.exit(sys.version_info < (3, 10))" *> $null
    return ($LASTEXITCODE -eq 0)
}
$hasPy = Test-Python py @("-3")
$hasPython = Test-Python python
$offlineDir = Join-Path (Get-Location) "offline"
$offlineOk = $true
if ($Offline) {
    if (-not (Test-Path $offlineDir)) { throw "There's no offline folder here, so the offline setup can't run. Run the offline installer again." }
    # The bundled packages are built for Python 3.12 only.
    if (-not (Test-Path $userPython) -and -not (Test-Python py @("-3.12"))) {
        $pyInstaller = Get-ChildItem -Path $offlineDir -Filter "python-3.12*-amd64.exe" | Select-Object -First 1
        if (-not $pyInstaller) { throw "The offline folder has no Python 3.12 installer. Run the offline installer again." }
        Write-Host "Installing Python 3.12 from this installer ..." -ForegroundColor Cyan
        $proc = Start-Process -FilePath $pyInstaller.FullName -ArgumentList "/quiet", "InstallAllUsers=0", "Include_test=0", "InstallLauncherAllUsers=0" -Wait -PassThru
        if ($proc.ExitCode -ne 0 -or -not (Test-Path $userPython)) { throw "Python 3.12 didn't install (exit code $($proc.ExitCode))." }
    }
} elseif ($InstallPython -and -not $hasPy -and -not $hasPython -and -not (Test-Path $userPython)) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) { throw $needPython }
    Write-Host "Installing Python 3.12 for you (winget) ..." -ForegroundColor Cyan
    $ErrorActionPreference = "Continue"
    winget install -e --id Python.Python.3.12 --scope user --accept-package-agreements --accept-source-agreements
    $ErrorActionPreference = "Stop"
}
New-ArvexVenv
# Check right after the venv command, before any other program runs.
if ($LASTEXITCODE -ne 0) { throw $needPython }
& .\.venv\Scripts\python.exe -c "import sys; sys.exit(sys.version_info < (3, 10))"
if ($LASTEXITCODE -ne 0) { Remove-Item -Recurse -Force .venv; throw $needPython }
if ($Offline) {
    & .\.venv\Scripts\python.exe -c "import sys; sys.exit(sys.version_info[:2] != (3, 12))"
    if ($LASTEXITCODE -ne 0) { throw "The offline packages need Python 3.12, but .venv uses another version. Delete the .venv folder and run setup again." }
}

if ($Offline) {
    Write-Host "Installing ARVEX dependencies from this installer ..." -ForegroundColor Cyan
    # The same hash-checked lock as online, from the bundled wheels only.
    & .\.venv\Scripts\python.exe -m pip install --no-index --find-links (Join-Path $offlineDir "wheels") --require-hashes -r requirements.lock
    if ($LASTEXITCODE -ne 0) { throw "Installing dependencies from the offline folder failed. See the messages above." }
} else {
    Install-ArvexPackages
}

$envIsNew = $false
if (-not (Test-Path .env)) {
    Copy-Item .env.example .env
    $envIsNew = $true
    Write-Host "Created .env." -ForegroundColor Yellow
}

# Which brain (#47). The key is only ever typed into Notepad: this script never reads it into a variable,
# prints a line of .env or logs it. -Quiet makes Select-String answer only true or false.
function Test-EnvSet([string]$name) {
    return [bool](Select-String -Path .env -Pattern "^\s*$name\s*=\s*\S" -Quiet)
}
$claudeHow = "Paste your key after ANTHROPIC_API_KEY= on line 12, then save and close Notepad."

if ($Offline) {
    # The local brain from the offline folder: Ollama, then its model copied straight into Ollama's store.
    $ollamaExe = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
    if (-not (Test-Path $ollamaExe) -and -not (Get-Command ollama -ErrorAction SilentlyContinue)) {
        Write-Host "Installing Ollama, the local brain, from this installer ..." -ForegroundColor Cyan
        try {
            # No -Wait: it also waits for the Ollama app the installer starts at the end, so setup would hang.
            # Wait for the installer alone, for at most 10 minutes.
            $proc = Start-Process -FilePath (Join-Path $offlineDir "OllamaSetup.exe") -ArgumentList "/VERYSILENT", "/NORESTART", "/SUPPRESSMSGBOXES" -PassThru
            $null = $proc.Handle  # keeps the exit code readable once it has finished
            if (-not $proc.WaitForExit(600000)) { throw "it was still running after 10 minutes" }
            if ($proc.ExitCode -ne 0) { throw "exit code $($proc.ExitCode)" }
        } catch {
            Write-Host "Ollama didn't install ($_). Hearing and voice still work; run setup.ps1 -Offline again to retry." -ForegroundColor Yellow
            $offlineOk = $false
        }
    }
    Write-Host "Copying the local brain's model (qwen2.5:3b, about 2 GB) ..." -ForegroundColor Cyan
    $ErrorActionPreference = "Continue"
    & .\.venv\Scripts\python.exe scripts\offline_bundle.py install-model (Join-Path $offlineDir "ollama")
    $modelOk = ($LASTEXITCODE -eq 0)
    & .\.venv\Scripts\python.exe -m arvex.envfile ARVEX_BACKUP_BRAIN ollama
    $brainSaved = ($LASTEXITCODE -eq 0)
    $ErrorActionPreference = "Stop"
    if (-not $modelOk) {
        Write-Host "The model wasn't copied into Ollama (see above). Run setup.ps1 -Offline again to retry." -ForegroundColor Yellow
        $offlineOk = $false
    }
    if (-not $brainSaved) { throw "ARVEX_BACKUP_BRAIN=ollama couldn't be saved in .env." }
}

$hasBrain = (Test-EnvSet "ANTHROPIC_API_KEY") -or (Test-EnvSet "ARVEX_BACKUP_BRAIN")
# The offline install has just set up its brain: no menu (setup.ps1 -ChooseBrain still works later).
$askBrain = -not $Offline -and ($ChooseBrain -or $envIsNew -or -not $hasBrain)
if ($askBrain -and ([Console]::IsInputRedirected -or -not [Environment]::UserInteractive)) {
    Write-Host "No one to ask which brain to use. Run setup.ps1 -ChooseBrain in a window to pick one." -ForegroundColor Yellow
    $askBrain = $false
} elseif (-not $askBrain) {
    Write-Host "A brain is already set up. Run setup.ps1 -ChooseBrain to pick again."
}
if ($askBrain) {
    $ErrorActionPreference = "Continue"
    $pick = @(& .\.venv\Scripts\python.exe -m arvex.hardware --pick)
    $pickOk = ($LASTEXITCODE -eq 0 -and $pick.Count -eq 2 -and $pick[0] -match '^[a-z0-9.:-]+$')
    $ErrorActionPreference = "Stop"
    $tag = if ($pickOk) { $pick[0] } else { "none" }
    Write-Host ""
    Write-Host $(if ($pickOk) { $pick[1] } else { "This PC's hardware couldn't be checked." })
    $default = if ($tag -eq "none") { "1" } else { "3" }
    Write-Host "Which brain should ARVEX use?" -ForegroundColor Cyan
    Write-Host "  1) Claude: online, best answers. Needs an Anthropic key."
    Write-Host "  2) Free local brain: private, works offline. No key needed."
    Write-Host "  3) Both: local first, Claude for hard questions."
    while ($true) {
        $answer = "$(Read-Host "Type 1, 2 or 3 and press Enter (Enter = $default)")".Trim()
        if ($answer -eq "") { $answer = $default }
        if (@("1", "2", "3") -contains $answer) { break }
        Write-Host "Please type 1, 2 or 3, or just press Enter for $default."
    }
    $localOk = $false
    if ($answer -ne "1") {
        $model = $tag
        if ($tag -eq "none") {
            Write-Host "This PC is short on room for a local brain, so it may be slow or fail. Trying anyway." -ForegroundColor Yellow
            $model = "qwen2.5:3b"
        }
        $ErrorActionPreference = "Continue"
        & cmd.exe /c "scripts\setup-local-brain.bat" $model nopause
        $localOk = ($LASTEXITCODE -eq 0)
        $ErrorActionPreference = "Stop"
        if (-not $localOk) {
            Write-Host "The local brain didn't install. You can run scripts\setup-local-brain.bat again later. For now, here's how to use Claude:" -ForegroundColor Yellow
            Write-Host "Open .env in Notepad (notepad .env). $claudeHow"
        }
    }
    # 3 turns local first on; 1 and 2 turn it off if an earlier choice had it on.
    $localFirst = if ($answer -eq "3" -and $localOk) { "true" } elseif ($answer -ne "3" -and (Test-EnvSet "ARVEX_LOCAL_FIRST")) { "false" } else { "" }
    if ($localFirst) {
        $ErrorActionPreference = "Continue"
        & .\.venv\Scripts\python.exe -m arvex.envfile ARVEX_LOCAL_FIRST $localFirst
        $ErrorActionPreference = "Stop"
        if ($LASTEXITCODE -ne 0) {
            Write-Host "Local first couldn't be saved. Say ""ARVEX, use local first"" once ARVEX is running." -ForegroundColor Yellow
        } elseif ($localFirst -eq "true") {
            Write-Host "Local first is on: easy questions stay on this PC, harder ones go to Claude." -ForegroundColor Green
        }
    }
    if ($answer -eq "1" -or ($answer -eq "3" -and $localOk)) {
        Write-Host "Notepad is opening .env. $claudeHow" -ForegroundColor Yellow
        Start-Process notepad.exe -ArgumentList ".env" -Wait
    }
}

if ($Offline) {
    if ($offlineOk) {
        # Everything is installed from it, so don't keep a second copy of about 2 GB.
        Remove-Item -Recurse -Force $offlineDir -ErrorAction SilentlyContinue
        if (Test-Path $offlineDir) { Write-Host "The offline folder couldn't be removed; you can delete $offlineDir by hand." -ForegroundColor Yellow }
    } else {
        Write-Host "Kept the offline folder so setup can retry:  powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Offline" -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "Setup complete." -ForegroundColor Green
$step = 1
if (-not (Test-EnvSet "ANTHROPIC_API_KEY")) {
    $optional = if (Test-EnvSet "ARVEX_BACKUP_BRAIN") { " (optional: the free local brain answers without it)" } else { "" }
    Write-Host "$step. Put your API key in .env  (notepad .env)$optional"
    $step++
}
Write-Host "$step. Check everything:  .venv\Scripts\python -m arvex --check"
Write-Host "$($step + 1). Start ARVEX:       scripts\run.bat"

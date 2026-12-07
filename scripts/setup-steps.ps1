# Two steps of setup.ps1, which dot-sources this file from $PSScriptRoot. They read setup.ps1's variables
# ($Offline, $userPython, $hasPy, $hasPython, $needPython), and a throw ends setup through its trap.

# The .venv, with the right Python. setup.ps1 checks $LASTEXITCODE right after this returns.
function New-ArvexVenv {
    if ($Offline) {
        if (Test-Path $userPython) { & $userPython -m venv .venv } else { py -3.12 -m venv .venv }
    } elseif (-not $hasPy -and -not $hasPython -and (Test-Path $userPython)) {
        # Just installed: this window's PATH doesn't know it yet.
        & $userPython -m venv .venv
    } elseif ($hasPy) {
        # Prefer 3.12, which every dependency has wheels for; otherwise the newest installed Python 3.
        # Windows PowerShell treats native stderr as an error under "Stop", so relax it for this probe.
        $ErrorActionPreference = "Continue"
        py -3.12 -c "pass" *> $null
        $has312 = ($LASTEXITCODE -eq 0)
        $ErrorActionPreference = "Stop"
        if ($has312) { py -3.12 -m venv .venv } else { py -3 -m venv .venv }
    } elseif ($hasPython) {
        python -m venv .venv
    } else {
        throw $needPython
    }
}

# The online install: the hash-checked packages, then the offline voice.
function Install-ArvexPackages {
    Write-Host "Installing ARVEX dependencies (a few minutes the first time) ..." -ForegroundColor Cyan
    & .\.venv\Scripts\python.exe -m pip install --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw "Updating pip failed. Check your internet connection and run setup again." }
    # requirements.lock (#1161): the exact, hash-checked versions that passed the tests and the security scan.
    & .\.venv\Scripts\python.exe -m pip install --require-hashes -r requirements.lock
    if ($LASTEXITCODE -ne 0) { throw "Installing dependencies failed. See the messages above." }

    Write-Host "Downloading ARVEX's voice that runs on this PC, so it works without internet (about 450 MB) ..." -ForegroundColor Cyan
    $ErrorActionPreference = "Continue"
    & .\.venv\Scripts\python.exe -m arvex --download-voice
    if ($LASTEXITCODE -ne 0) {
        Write-Host "The backup voice didn't download. ARVEX still works; run setup again later to get it." -ForegroundColor Yellow
    }
    $ErrorActionPreference = "Stop"
}

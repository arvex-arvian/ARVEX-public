@echo off
rem Double-click once to install the free backup brain on this PC (#216): Ollama and the qwen2.5:3b model.
rem Nothing you say to it leaves the PC. About 2 GB to download. To pick another model: setup-local-brain.bat qwen2.5:7b
rem setup.ps1 (#47) adds a second word, nopause, so the window doesn't wait for a key in the middle of setup.
setlocal
cd /d "%~dp0.."
set "PAUSE=pause"
if /i "%~2"=="nopause" set "PAUSE=rem"
if not exist ".venv\Scripts\python.exe" (
    echo Run scripts\setup.bat first.
    %PAUSE%
    exit /b 1
)
set "MODEL=%~1"
if "%MODEL%"=="" set "MODEL=qwen2.5:3b"
echo Checking what this PC can run...
.venv\Scripts\python -m arvex --hardware
echo.
set "OLLAMA=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not exist "%OLLAMA%" (
    where ollama >nul 2>nul && set "OLLAMA=ollama"
)
if not exist "%OLLAMA%" if not "%OLLAMA%"=="ollama" (
    echo Installing Ollama ^(Windows may ask "Do you want to allow this app to make changes?": click Yes^)...
    winget install --id Ollama.Ollama -e --accept-source-agreements --accept-package-agreements || goto :no_winget
)
if not exist "%OLLAMA%" if not "%OLLAMA%"=="ollama" goto :no_winget
echo Downloading the model %MODEL% (this takes a few minutes)...
"%OLLAMA%" pull %MODEL% || goto :failed
.venv\Scripts\python -m arvex.envfile ARVEX_BACKUP_BRAIN ollama || goto :failed
if not "%MODEL%"=="qwen2.5:3b" (
    .venv\Scripts\python -m arvex.envfile ARVEX_BACKUP_BRAIN_MODEL %MODEL% || goto :failed
)
echo.
echo Done. Restart ARVEX, then ask "ARVEX, is the backup brain ready?".
echo To save Claude credit too, say "ARVEX, use local first".
%PAUSE%
exit /b 0
:no_winget
echo.
echo Ollama couldn't be installed automatically. Download it from https://ollama.com/download,
echo install it, then double-click this file again.
%PAUSE%
exit /b 1
:failed
echo.
echo Something went wrong above. Check the internet and run this again.
%PAUSE%
exit /b 1

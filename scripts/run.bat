@echo off
rem Double-click to start ARVEX. Extra options are passed through, e.g. run.bat --windowed
cd /d "%~dp0.."
rem Black window, green text: the ARVEX console look
color 0A
if not exist .venv\Scripts\python.exe (
  echo ARVEX is not set up yet. Run scripts\setup.bat first.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m arvex %*
if errorlevel 1 pause

@echo off
rem Double-click to see ARVEX's face cycling its states. No API key needed.
cd /d "%~dp0.."
if not exist .venv\Scripts\python.exe (
  echo ARVEX is not set up yet. Run scripts\setup.bat first.
  pause
  exit /b 1
)
.venv\Scripts\python.exe -m arvex --demo %*
if errorlevel 1 pause

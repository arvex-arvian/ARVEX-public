@echo off
rem Starts ARVEX each time you sign in to Windows (#978), for the laptop that runs the autopilot.
rem Puts a shortcut in Windows' Startup folder that opens scripts\run.bat in a normal console window,
rem so you can always see ARVEX is running and close it. Run it again any time;
rem "install-autostart.bat remove" takes the shortcut away again.
cd /d "%~dp0.."
if not exist .venv\Scripts\python.exe (
  echo ARVEX is not set up yet. Run scripts\setup.bat first.
  pause
  exit /b 1
)
set "LINK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ARVEX.lnk"

if /i "%~1"=="remove" (
  del "%LINK%" 2>nul
  echo ARVEX no longer starts when you sign in. Start it with scripts\run.bat.
  pause
  exit /b 0
)

powershell -NoProfile -ExecutionPolicy Bypass -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK); $s.TargetPath = (Resolve-Path 'scripts\run.bat').Path; $s.WorkingDirectory = (Get-Location).Path; $s.Description = 'Starts ARVEX when you sign in'; $s.Save()"
if errorlevel 1 (
  echo Couldn't make the Startup shortcut.
  pause
  exit /b 1
)
echo.
echo Done. ARVEX starts in its own window each time you sign in to Windows.
echo For the autopilot, also set ARVEX_AUTOPILOT=1 in .env on this laptop only,
echo and see docs\SETUP_WINDOWS.md, "Run the autopilot unattended", for the power settings.
pause

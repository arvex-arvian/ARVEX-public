@echo off
rem Lets the iPhone app start ARVEX when it isn't running (docs\IPHONE.md, "Start ARVEX from the phone").
rem Puts a shortcut in Windows' Startup folder that runs the small ARVEX starter (arvex\starter.py)
rem with no window each time you sign in, starts it now, and tells Tailscale to pass /starter to it.
rem The phone address / goes to the starter too (#1579): it shows ARVEX's own page while ARVEX runs and
rem "ARVEX is stopped" with a Start button while it doesn't. The phone app's other paths go straight to ARVEX.
rem Tailnet only (tailscale serve): never Funnel.
rem Run it again any time; "install-starter.bat remove" takes it all away again.
cd /d "%~dp0.."
if not exist .venv\Scripts\pythonw.exe (
  echo ARVEX is not set up yet. Run scripts\setup.bat first.
  pause
  exit /b 1
)
set "LINK=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ARVEX starter.lnk"
set "STARTER_PORT=8767"
set "PHONE_PORT=8766"
for /f "usebackq tokens=1,* delims==" %%a in (`findstr /b /c:"ARVEX_STARTER_PORT=" .env 2^>nul`) do if not "%%b"=="" set "STARTER_PORT=%%b"
for /f "usebackq tokens=1,* delims==" %%a in (`findstr /b /c:"ARVEX_PHONE_PORT=" .env 2^>nul`) do if not "%%b"=="" set "PHONE_PORT=%%b"
rem The phone app's paths that go straight to ARVEX's phone server (PHONE_PATHS in arvex\starter.py).
set "PHONE_PATHS=/api /static /face /sw.js /manifest.webmanifest"

if /i "%~1"=="remove" (
  del "%LINK%" 2>nul
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'pythonw.exe' -and $_.CommandLine -like '*-m arvex.starter*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
  tailscale serve --https=443 --set-path /starter off
  for %%p in (%PHONE_PATHS%) do tailscale serve --https=443 --set-path %%p off
  rem / goes back to ARVEX's phone server, as before the starter.
  tailscale serve --bg %PHONE_PORT%
  echo The ARVEX starter is removed. The iPhone app can't start ARVEX any more.
  pause
  exit /b 0
)

powershell -NoProfile -ExecutionPolicy Bypass -Command "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK); $s.TargetPath = (Resolve-Path '.venv\Scripts\pythonw.exe').Path; $s.Arguments = '-m arvex.starter'; $s.WorkingDirectory = (Get-Location).Path; $s.Description = 'Lets the ARVEX iPhone app start ARVEX'; $s.Save()"
if errorlevel 1 (
  echo Couldn't make the Startup shortcut.
  pause
  exit /b 1
)
rem Start it now too (it closes by itself if it's already running).
start "" ".venv\Scripts\pythonw.exe" -m arvex.starter
tailscale serve --bg --set-path /starter http://127.0.0.1:%STARTER_PORT%
if errorlevel 1 (
  echo Tailscale didn't take the /starter address. Check Tailscale is installed and signed in, then run this again.
  pause
  exit /b 1
)
rem Each phone path keeps its prefix on the way to ARVEX: /api/ws reaches 127.0.0.1:%PHONE_PORT% as /api/ws.
for %%p in (%PHONE_PATHS%) do (
  tailscale serve --bg --set-path %%p http://127.0.0.1:%PHONE_PORT%%%p
  if errorlevel 1 (
    echo Tailscale didn't take the %%p address. Check Tailscale is installed and signed in, then run this again.
    pause
    exit /b 1
  )
)
tailscale serve --bg --set-path / http://127.0.0.1:%STARTER_PORT%
if errorlevel 1 (
  echo Tailscale didn't take the / address. Check Tailscale is installed and signed in, then run this again.
  pause
  exit /b 1
)
echo.
echo Done. The ARVEX starter runs each time you sign in to Windows.
echo On the iPhone, when ARVEX is closed, open the app and press "Start".
pause

@echo off
rem ARVEX Air Control spike (#1207). Double-click to run. First run sets up a private venv (about 2 minutes).
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  echo Setting up Air Control the first time...
  py -3 -m venv .venv 2>nul || python -m venv .venv
  .venv\Scripts\python.exe -m pip install -q --upgrade pip
  .venv\Scripts\python.exe -m pip install -q -r requirements.txt
)
echo.
echo  ARVEX Air Control
echo  Point = move   Quick pinch = click   Thumb+middle = right click
echo  Pinch and hold = grab window   Flick and let go = throw it to that screen
echo  SPACE in the preview = pause   Q = quit   Hide your hand = stop
echo.
.venv\Scripts\python.exe air_mouse.py
if errorlevel 1 pause

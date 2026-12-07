@echo off
rem Double-click to bring ARVEX back from the Google Drive backup (docs\RESTORE.md).
rem Practice run into an empty scratch folder:  RESTORE-ARVEX.bat -Drill D:\drill
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0restore.ps1" %*
set code=%errorlevel%
pause
exit /b %code%

@echo off
rem Double-click this. Windows asks "Allow changes?": click Yes.
net session >nul 2>&1 || (powershell -NoProfile -Command "Start-Process '%~f0' -Verb RunAs" & exit /b)
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install-as-admin.ps1"

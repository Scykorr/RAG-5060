@echo off
REM L1h: one-click wrapper (no new deps). Elevates ExecutionPolicy for this process only.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-root.ps1" -Wizard %*
if errorlevel 1 pause

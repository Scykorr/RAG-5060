@echo off
cd /d "%~dp0"
title RAG5060 start
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1"
echo.
pause

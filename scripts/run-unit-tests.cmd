@echo off
REM Dev/test only — never install pytest into the production API image.
REM Prepares D:\Caches\venvs\rag5060-dev if missing, then runs tests\unit.
setlocal
cd /d "%~dp0.."

set "VENV=D:\Caches\venvs\rag5060-dev"
set "PY=%VENV%\Scripts\python.exe"
set "PIP=%VENV%\Scripts\pip.exe"

if not exist "%PY%" (
  echo [run-unit-tests] creating venv at %VENV%
  py -3.11 -m venv "%VENV%" 2>nul || python -m venv "%VENV%"
  if errorlevel 1 (
    echo [run-unit-tests] failed to create venv
    exit /b 1
  )
)

"%PY%" -c "import pytest" 2>nul
if errorlevel 1 (
  echo [run-unit-tests] installing requirements-dev.txt
  "%PY%" -m pip install -U pip
  "%PY%" -m pip install -r requirements-dev.txt
  if errorlevel 1 exit /b 1
)

set PYTHONPATH=%CD%
echo [run-unit-tests] PYTHONPATH=%PYTHONPATH%
"%PY%" -m pytest tests\unit -q --tb=line %*
exit /b %ERRORLEVEL%

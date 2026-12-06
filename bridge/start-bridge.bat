@echo off
setlocal
rem ============================================================
rem  SC Telemetry bridge - double-click to run.
rem  Keep this window open while you play; close it to stop.
rem
rem  Settings (only change these if you need to):
set "SC_DIR=C:\Program Files\Roberts Space Industries\StarCitizen"
set "CHANNEL=LIVE"
rem    SC_DIR  = your Star Citizen install folder (the one with LIVE / PTU in it)
rem    CHANNEL = LIVE or PTU
rem ============================================================

cd /d "%~dp0"
title SC Telemetry bridge

set "ARGS=--sc-dir "%SC_DIR%" --channel %CHANNEL%"
if /i "%~1"=="demo" (
    set "ARGS=--fake"
    echo DEMO MODE: made-up flight data, no game needed, no keys are pressed.
)
if /i "%~1"=="record" (
    if not exist "recordings" mkdir "recordings"
    for /f %%t in ('powershell -NoProfile -Command "Get-Date -Format yyyyMMdd-HHmmss"') do set "STAMP=%%t"
)
if /i "%~1"=="record" (
    set "ARGS=%ARGS% --record recordings\session-%STAMP%.jsonl"
    echo RECORDING to recordings\session-%STAMP%.jsonl
)

rem --- the packaged version: SC-Bridge.exe next to this file ---
if exist "SC-Bridge.exe" (
    "SC-Bridge.exe" %ARGS%
    goto done
)

rem --- the Python version (from the repo) ---
if exist ".venv\Scripts\python.exe" goto run_python

echo First run: setting up Python packages (one time, takes a minute)...
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY (
    where python >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo.
    echo Python 3.10 or newer is needed for this version of the bridge.
    echo Get it from https://www.python.org/downloads/ - tick "Add python.exe to PATH" when installing.
    echo Or download the release zip instead, which has SC-Bridge.exe and needs no Python.
    goto done
)
%PY% -m venv .venv || goto setup_failed
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto setup_failed

:run_python
".venv\Scripts\python.exe" bridge.py %ARGS%
goto done

:setup_failed
echo.
echo Setting up Python packages failed - see the messages above.
rmdir /s /q ".venv" 2>nul

:done
echo.
echo The bridge has stopped.
pause

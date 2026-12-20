@echo off
rem =====================================================================
rem  FinE AI - start the application (double-click this file)
rem  Opens http://127.0.0.1:5000 in your browser. Press Ctrl+C to stop.
rem =====================================================================
setlocal EnableExtensions
cd /d "%~dp0"
title FinE AI server
set "VPY=%~dp0.venv\Scripts\python.exe"

if not exist "%VPY%" goto :nosetup
if not exist ".env" goto :nosetup
if not exist "instance\fine_ai.db" goto :nosetup

echo [..] Checking the installation ...
"%VPY%" manage.py preflight
if errorlevel 1 goto :fail

echo [..] Starting FinE AI - your browser will open automatically.
"%VPY%" serve.py --open-browser
if errorlevel 1 goto :fail
endlocal & exit /b 0

:nosetup
echo [ERROR] FinE AI is not set up yet (missing .venv, .env or database).
echo         Double-click setup.bat first, then run.bat again.
goto :fail

:fail
echo.
echo [FAILED] FinE AI could not start. Read the message above.
echo          Common fixes: run setup.bat again, or change SERVER_PORT in .env if port 5000 is busy.
echo          More help: docs\troubleshooting.md
if not "%FINE_NO_PAUSE%"=="1" pause
endlocal & exit /b 1

@echo off
rem =====================================================================
rem  FinE AI - one-time setup (double-click this file)
rem  Creates .venv, installs verified packages, prepares the database,
rem  creates demo accounts and loads data. No administrator rights needed.
rem  Options:  setup.bat --offline     (skip all internet data downloads)
rem =====================================================================
setlocal EnableExtensions
cd /d "%~dp0"
title FinE AI setup
echo.
echo ============================================================
echo   FinE AI - setup
echo   Folder: %CD%
echo ============================================================
echo.

rem ---- 1. Find Python 3.14 -------------------------------------------
set "PYCMD="
py -3.14 -c "import sys" >nul 2>&1
if not errorlevel 1 set "PYCMD=py -3.14"
if defined PYCMD goto :havepy
python -c "import sys; raise SystemExit(0 if sys.version_info[:2] == (3, 14) else 1)" >nul 2>&1
if not errorlevel 1 set "PYCMD=python"
if defined PYCMD goto :havepy
echo [ERROR] Python 3.14 was not found.
echo         Install Python 3.14 from https://www.python.org/downloads/windows/
echo         and tick "Add python.exe to PATH" during installation. Then run setup.bat again.
goto :fail

:havepy
for /f "delims=" %%v in ('%PYCMD% -c "import platform; print(platform.python_version())"') do set "PYVER=%%v"
echo [OK] Python %PYVER% found - command: %PYCMD%
if not "%PYVER%"=="3.14.6" echo [NOTE] FinE AI was verified on Python 3.14.6 - you have %PYVER%. It should still work.

rem ---- 2. Virtual environment ------------------------------------------
if exist ".venv\Scripts\python.exe" goto :venvok
echo [..] Creating the project virtual environment in .venv ...
%PYCMD% -m venv .venv
if errorlevel 1 goto :fail
:venvok
set "VPY=%~dp0.venv\Scripts\python.exe"
echo [OK] Virtual environment ready: .venv

rem ---- 3. Packages (pre-built wheels only - nothing is compiled) -------
echo [..] Installing core packages - this can take a few minutes the first time ...
"%VPY%" -m pip install --upgrade pip --disable-pip-version-check -q
"%VPY%" -m pip install --only-binary=:all: --disable-pip-version-check -q -r requirements-core.txt
if errorlevel 1 goto :pipfail
echo [OK] Core packages installed.
echo [..] Installing optional machine-learning packages (NumPy, SciPy, scikit-learn) ...
"%VPY%" -m pip install --only-binary=:all: --disable-pip-version-check -q -r requirements-ml.txt
if errorlevel 1 echo [WARN] Optional ML packages could not be installed. FinE AI will use its pure-Python models instead.
"%VPY%" -m pip install --only-binary=:all: --disable-pip-version-check -q -r requirements-dev.txt
if errorlevel 1 echo [WARN] Test tools (pytest) could not be installed - verify.bat will be limited.

rem ---- 4. Check that compiled components are allowed to load -----------
"%VPY%" -c "import flask, sqlalchemy, reportlab, anthropic, waitress" 2>nul
if errorlevel 1 goto :importfail
echo [OK] Core components load correctly.

rem ---- 5. Configuration and database ------------------------------------
"%VPY%" scripts\setup\create_env.py
if errorlevel 1 goto :fail
echo [..] Preparing database, demo accounts and data - about 2-5 minutes with internet access ...
"%VPY%" manage.py setup %*
if errorlevel 1 goto :fail

echo.
echo ============================================================
echo   SETUP COMPLETE
echo   1. Your demo login details are in:  instance\DEMO_CREDENTIALS.txt
echo   2. Start FinE AI by double-clicking: run.bat
echo   3. Optional: add API keys to .env  (see QUICKSTART.md)
echo ============================================================
if not "%FINE_NO_PAUSE%"=="1" pause
endlocal & exit /b 0

:pipfail
echo [ERROR] Package installation failed. Check your internet connection and run setup.bat again.
echo         If a proxy is required, set HTTPS_PROXY first. See docs\troubleshooting.md
goto :fail

:importfail
echo [ERROR] A required component could not be loaded. Windows security may have blocked a compiled file.
echo         Run:  .venv\Scripts\python.exe -c "import flask, sqlalchemy, reportlab, anthropic"
echo         to see the exact message, then follow docs\troubleshooting.md - do not disable Windows security.
goto :fail

:fail
echo.
echo [FAILED] Setup did not complete. Read the messages above, fix the issue and run setup.bat again.
echo          Setup is safe to re-run: completed steps are skipped.
if not "%FINE_NO_PAUSE%"=="1" pause
endlocal & exit /b 1

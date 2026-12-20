@echo off
rem =====================================================================
rem  FinE AI - verify the installation (self-check + automated tests)
rem  Does not need internet. Takes about 1-2 minutes.
rem =====================================================================
setlocal EnableExtensions
cd /d "%~dp0"
title FinE AI verification
set "VPY=%~dp0.venv\Scripts\python.exe"
if not exist "%VPY%" goto :nosetup

echo ============================================================
echo   1/2  Installation self-check
echo ============================================================
"%VPY%" manage.py verify
set "CHECK=%ERRORLEVEL%"

echo.
echo ============================================================
echo   2/2  Automated test suite (offline; live provider tests are skipped)
echo ============================================================
"%VPY%" -m pytest -q -p no:warnings
set "TESTS=%ERRORLEVEL%"

echo.
if "%CHECK%%TESTS%"=="00" (echo RESULT: all checks passed.) else (echo RESULT: see the messages above - self-check=%CHECK% tests=%TESTS% [0 = ok].)
echo Optional: run real-provider checks with:  .venv\Scripts\python.exe -m pytest --live tests\integration\test_live.py
if not "%FINE_NO_PAUSE%"=="1" pause
if "%CHECK%%TESTS%"=="00" (endlocal & exit /b 0) else (endlocal & exit /b 1)

:nosetup
echo [ERROR] Run setup.bat first.
if not "%FINE_NO_PAUSE%"=="1" pause
endlocal & exit /b 1

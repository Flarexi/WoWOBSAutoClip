@echo off
setlocal
title WoWOBSAutoClip Lite Launcher
cd /d "%~dp0"
set "SCRIPT_NAME=WoWOBSAutoClip Lite.py"
if not exist "WoWOBSAutoClip Lite.py" if exist "WoWOBSAutoClip.Lite.py" set "SCRIPT_NAME=WoWOBSAutoClip.Lite.py"

:: Use a clean, subtle color (Cyan)
color 0B

echo.
echo  --------------------------------------------------
echo           W o W   O B S   A u t o C l i p
echo  [ Lite - Raids - Mythic+ - Retail - Classic - Forever ]
echo  --------------------------------------------------
echo.

:: Detect Python 3.10+ (prefer py launcher, fallback to python; skip Windows Store stub)
set "PYTHON_CMD="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if %errorlevel% equ 0 set "PYTHON_CMD=py -3"
if defined PYTHON_CMD goto :check_script
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if %errorlevel% equ 0 set "PYTHON_CMD=python"
if defined PYTHON_CMD goto :check_script
echo [ERROR] Python 3.10 or newer is not installed or not in your PATH.
echo Please install Python from https://www.python.org/
pause
exit /b 1

:check_script
if exist "%SCRIPT_NAME%" goto :check_deps
echo [ERROR] Could not find "WoWOBSAutoClip Lite.py" or "WoWOBSAutoClip.Lite.py" in "%CD%".
pause
exit /b 1

:check_deps
:: Try to import the library; if it fails, install it
%PYTHON_CMD% -c "import obswebsocket" >nul 2>&1
if %errorlevel% equ 0 goto :run_script
echo [INFO] obs-websocket-py library not found. Installing now...
if exist "requirements.txt" (
    %PYTHON_CMD% -m pip install -r requirements.txt
) else (
    %PYTHON_CMD% -m pip install obs-websocket-py
)
if %errorlevel% neq 0 goto :pip_failed
goto :run_script

:pip_failed
echo [ERROR] Failed to install required Python dependencies.
pause
exit /b 1

:run_script
echo Starting WoWOBSAutoClip Lite...
echo (Keep this window open while playing!)
echo.
%PYTHON_CMD% "%SCRIPT_NAME%"
set "EXIT_CODE=%errorlevel%"
pause
exit /b %EXIT_CODE%

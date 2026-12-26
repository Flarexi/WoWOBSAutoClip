@echo off
setlocal
cd /d "%~dp0"
title WoWOBSAutoClip Launcher
set "SCRIPT_NAME=WoWOBSAutoClip.py"

:: Use a clean, subtle color (Cyan)
color 0B

echo.
echo  --------------------------------------------------
echo           W o W   O B S   A u t o C l i p
echo   [ Raids - Mythic+ - Retail - Classic - Forever ]
echo  --------------------------------------------------
echo.

:: Detect Python reliably (prefer py -3 launcher, then python on PATH).
:: Run a version check so Windows Store app-alias stubs (exit 9009) fail cleanly.
set "PYTHON_CMD="
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if %errorlevel% equ 0 (
    set "PYTHON_CMD=py -3"
    goto :python_found
)

python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1
if %errorlevel% equ 0 (
    set "PYTHON_CMD=python"
    goto :python_found
)

echo [ERROR] Python 3.10+ is not installed or not in your PATH.
echo Please install Python from https://www.python.org/
pause
exit /b 1

:python_found
:: Verify obs-websocket-py is installed for the chosen Python interpreter
%PYTHON_CMD% -c "import obswebsocket" >nul 2>&1
if %errorlevel% equ 0 goto :check_script

echo [INFO] obs-websocket-py library not found. Installing now...
if exist "requirements.txt" (
    %PYTHON_CMD% -m pip install -r requirements.txt
) else (
    %PYTHON_CMD% -m pip install obs-websocket-py
)
if %errorlevel% neq 0 (
    echo [ERROR] Failed to install required Python dependencies.
    pause
    exit /b 1
)

:check_script
if not exist "%SCRIPT_NAME%" (
    echo [ERROR] Could not find "%SCRIPT_NAME%" in "%~dp0".
    pause
    exit /b 1
)

:: Run the script (Python prints [SUCCESS] and MONITORING ACTIVE once ready)
echo Starting WoWOBSAutoClip...
echo (Keep this window open while playing!)
echo.
%PYTHON_CMD% "%SCRIPT_NAME%"
set "APP_EXIT=%errorlevel%"

if not "%APP_EXIT%"=="0" (
    echo.
    echo [ERROR] WoWOBSAutoClip exited with code %APP_EXIT%.
)

pause
exit /b %APP_EXIT%

@echo off
title jiostb-rooted - 1-Click Jio STB Root & Magisk
cd /d "%~dp0"
where python >nul 2>&1
if errorlevel 1 (
    echo [x] Python 3 is required and was not found in PATH.
    pause
    exit /b 1
)
where adb >nul 2>&1
if errorlevel 1 (
    echo [x] ADB ^(Android Platform-Tools^) is required and was not found in PATH.
    pause
    exit /b 1
)
python root_stb.py %*
echo.
pause

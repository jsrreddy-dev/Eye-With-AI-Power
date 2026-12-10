@echo off
title Eye With AI Power
cd /d "%~dp0"

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo Python 3.10 or newer is required: https://www.python.org/downloads/
    pause
    exit /b 1
)

python run_desktop.py %*
if %errorlevel% neq 0 pause

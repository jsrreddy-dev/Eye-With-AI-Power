@echo off
title Eye With AI Power - Desktop Orchestrator
echo ========================================================
echo        EYE WITH AI POWER (Unity 6 ^& Blender)
echo ========================================================
echo.

cd /d "%~dp0"

echo [1/2] Checking Python environment...
python -c "import mss, fastapi, uvicorn" 2>nul
if %errorlevel% neq 0 (
    echo Installing missing python requirements...
    python -m pip install -r requirements.txt
)

echo [2/2] Launching Orchestrator...
python run_desktop.py

pause

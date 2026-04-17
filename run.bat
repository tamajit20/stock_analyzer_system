@echo off
REM Stock Analyzer System - Windows Startup Script

cd /d "%~dp0"

echo ================================================
echo Stock Analyzer System v1.0
echo Real-time Stock Analysis Engine
echo ================================================
echo.

REM Check Python installation
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not in PATH
    echo Please install Python 3.9+ from https://www.python.org/
    pause
    exit /b 1
)

REM Check if virtual environment exists
if not exist "venv" (
    echo Creating virtual environment...
    python -m venv venv
    echo Virtual environment created.
)

REM Activate virtual environment
call venv\Scripts\activate.bat

REM Install requirements
echo Installing requirements...
pip install -q -r requirements.txt
if errorlevel 1 (
    echo ERROR: Failed to install requirements
    pause
    exit /b 1
)

REM Check if already running
tasklist /FI "IMAGENAME eq python.exe" /FO CSV | find /I "python" >nul
if %errorlevel% equ 0 (
    echo WARNING: Python process already running. Attempts to start multiple instances.
    echo.
)

REM Show menu
echo.
echo SELECT MODE:
echo   1) TEST MODE (single sync cycle, no alerts)
echo   2) PRODUCTION MODE (continuous 5-min sync)
echo   3) EXIT
echo.

set /p mode="Enter choice (1-3): "

if "%mode%"=="1" (
    echo.
    echo Starting TEST MODE...
    echo (Will run one sync cycle and exit)
    echo.
    python main.py
) else if "%mode%"=="2" (
    echo.
    echo Starting PRODUCTION MODE...
    echo (Continuous 5-minute sync cycles)
    echo (Press Ctrl+C to stop)
    echo.
    python main.py
) else if "%mode%"=="3" (
    echo Goodbye!
    exit /b 0
) else (
    echo Invalid choice. Please run again.
    exit /b 1
)

pause

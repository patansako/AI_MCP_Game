@echo off
setlocal
cd /d "%~dp0"
if exist "python\python.exe" (
    call "Start Game.bat" --objects
    exit /b
)
if not exist ".venv\Scripts\python.exe" (
    echo See README.md for the local Python setup.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -B app.py --objects
if errorlevel 1 pause

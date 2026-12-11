@echo off
setlocal
set "TCL_LIBRARY="
set "TK_LIBRARY="
if not exist "%~dp0python\python.exe" (
    echo Extract the entire game ZIP to a folder before starting.
    pause
    exit /b 1
)
"%~dp0python\python.exe" -I -B "%~dp0AI_Robot_Control\app.py" %*
set "game_exit=%errorlevel%"
if not "%game_exit%"=="0" pause
exit /b %game_exit%

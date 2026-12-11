@echo off
rem AI Sales Copilot - stop backend and frontend.
rem Keep this file ASCII-only: cmd.exe reads .bat in the OEM codepage.
setlocal enabledelayedexpansion
cd /d "%~dp0"

echo Stopping servers...
call :freeport 8420
call :freeport 5173
echo Done.
pause
exit /b 0

:freeport
set "PORT=%~1"
for /f "tokens=5" %%P in ('netstat -ano ^| findstr /R /C:":%PORT% .*LISTENING"') do (
    echo   Stopping process %%P on port %PORT%
    taskkill /F /PID %%P >nul 2>&1
)
exit /b 0

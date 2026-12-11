@echo off
rem AI Sales Copilot - start backend and frontend in two windows.
rem Keep this file ASCII-only: cmd.exe reads .bat in the OEM codepage,
rem so non-ASCII text here breaks command parsing.
setlocal enabledelayedexpansion
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONIOENCODING=utf-8

if not exist "services\api\.venv2\Scripts\python.exe" (
    echo [ERROR] Missing environment: services\api\.venv2
    echo Create it with: python -m venv .venv2   [inside services\api]
    pause
    exit /b 1
)

if not exist "apps\desktop\node_modules" (
    echo [ERROR] Missing apps\desktop\node_modules
    echo Run: cd apps\desktop  ^&^&  npm install
    pause
    exit /b 1
)

rem A stale server makes the new one exit with "address already in use",
rem which looks like a silent crash, so free both ports first.
echo Checking ports 8420 and 5173...
call :freeport 8420
call :freeport 5173

echo Starting backend on port 8420...
start "Copilot API" /D "%~dp0services\api" cmd /k ".venv2\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8420"

call :waitport 8420 120
if errorlevel 1 (
    echo.
    echo [ERROR] Backend did not open port 8420 within 120 seconds.
    echo Look at the "Copilot API" window - it shows the error.
    pause
    exit /b 1
)
echo Backend is listening on 8420.

echo Starting frontend on port 5173...
start "Copilot UI" /D "%~dp0apps\desktop" cmd /k "npm run dev -- --host 127.0.0.1"

call :waitport 5173 120
if errorlevel 1 (
    echo.
    echo [ERROR] Frontend did not open port 5173 within 120 seconds.
    echo Look at the "Copilot UI" window - it shows the error.
    pause
    exit /b 1
)
echo Frontend is listening on 5173.

echo.
echo All good. Opening http://127.0.0.1:5173
echo Keep the "Copilot API" and "Copilot UI" windows open - they are the servers.
echo To stop everything, run stop.bat
echo.
start "" "http://127.0.0.1:5173/"
pause
exit /b 0

:waitport
set "PORT=%~1"
set "LIMIT=%~2"
set /a WAITED=0
:waitport_loop
for /f "tokens=5" %%P in ('netstat -ano ^| findstr /R /C:":%PORT% .*LISTENING"') do exit /b 0
if !WAITED! GEQ %LIMIT% exit /b 1
ping -n 2 127.0.0.1 >nul
set /a WAITED+=1
goto :waitport_loop

:freeport
set "PORT=%~1"
for /f "tokens=5" %%P in ('netstat -ano ^| findstr /R /C:":%PORT% .*LISTENING"') do (
    echo   Port %PORT% is busy - stopping process %%P
    taskkill /F /PID %%P >nul 2>&1
)
exit /b 0

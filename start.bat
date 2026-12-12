@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
title Downloader

rem Prefer the py launcher: "python" can be the Microsoft Store placeholder.
set "PY="
py -3 -c "import sys" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys" >nul 2>&1 && set "PY=python"
if not defined PY (
    echo Python 3 was not found. Install it from python.org and try again.
    goto :fail
)

where ffmpeg >nul 2>&1 || echo Warning: ffmpeg was not found, best quality videos will fail. Install it with: winget install Gyan.FFmpeg

rem .ok holds a copy of requirements.txt, written only after a successful install.
fc /b "backend\requirements.txt" "backend\.venv\.ok" >nul 2>&1
if errorlevel 1 (
    echo Setting up the Python environment...
    if not exist "backend\.venv\Scripts\python.exe" %PY% -m venv backend\.venv
    backend\.venv\Scripts\python.exe -m pip install -q -r backend\requirements.txt || goto :fail
    copy /y "backend\requirements.txt" "backend\.venv\.ok" >nul
)

rem Rebuild the interface only when frontend/ changed (its git tree id is kept next to the build).
set "UI_REV=none"
for /f %%i in ('git rev-parse HEAD:frontend 2^>nul') do set "UI_REV=%%i"
set "BUILT_REV="
if exist "backend\app\static\.rev" set /p BUILT_REV=<"backend\app\static\.rev"
set "NEED_UI="
if not exist "backend\app\static\index.html" set "NEED_UI=1"
if not "%UI_REV%"=="none" if not "%UI_REV%"=="%BUILT_REV%" set "NEED_UI=1"
if defined NEED_UI (
    where npm >nul 2>&1 || (echo Node.js was not found. Install it first. & goto :fail)
    echo Building the interface ^(only after an update^)...
    pushd frontend
    if not exist node_modules call npm install || goto :fail
    call npm run build || goto :fail
    popd
    >"backend\app\static\.rev" echo %UI_REV%
)

if /i "%~1"=="--setup-only" (
    start "" phone-mode.bat
    exit /b 0
)

echo Downloader runs at http://127.0.0.1:8787  (close this window to stop it)
start "" cmd /c "ping -n 4 127.0.0.1 >nul & start http://127.0.0.1:8787"
cd backend
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8787 || goto :fail
goto :eof

:fail
echo.
echo Downloader stopped with an error. See the messages above.
pause
exit /b 1

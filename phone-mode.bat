@echo off
setlocal
cd /d "%~dp0"

rem Phone mode: no browser, no console. Tailscale connects, the app serves this PC and paired phones,
rem a tray icon appears. Quit from the tray icon (Tailscale disconnects again).
if not exist "backend\.venv\Scripts\pythonw.exe" goto :setup
fc /b "backend\requirements.txt" "backend\.venv\.ok" >nul 2>&1 || goto :setup
if not exist "backend\app\static\index.html" goto :setup
set "UI_REV=none"
for /f %%i in ('git rev-parse HEAD:frontend 2^>nul') do set "UI_REV=%%i"
set "BUILT_REV="
if exist "backend\app\static\.rev" set /p BUILT_REV=<"backend\app\static\.rev"
if not "%UI_REV%"=="none" if not "%UI_REV%"=="%BUILT_REV%" goto :setup

cd backend
start "" ".venv\Scripts\pythonw.exe" -m app.phone_mode %*
exit /b 0

:setup
echo First run (or new requirements): setting up once, next starts are instant...
call start.bat --setup-only || exit /b 1
goto :eof

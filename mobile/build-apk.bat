@echo off
setlocal
cd /d "%~dp0"
rem Builds Downloader-debug.apk next to this file. Needs Node.js, JDK and the Android SDK.
rem Java's internal Unix sockets fail in long temp paths on some PCs ("Unable to establish loopback connection").
if not exist "%USERPROFILE%\.gradle\uds" mkdir "%USERPROFILE%\.gradle\uds"
set "JAVA_TOOL_OPTIONS=-Djdk.net.unixdomain.tmpdir=%USERPROFILE%\.gradle\uds"
if not exist node_modules call npm install || exit /b 1
call npm run sync || exit /b 1
"..\backend\.venv\Scripts\python.exe" make-icons.py || exit /b 1
pushd "%~dp0android"
call "%~dp0android\gradlew.bat" assembleDebug --no-daemon -q
if errorlevel 1 (popd & exit /b 1)
popd
copy /y "android\app\build\outputs\apk\debug\app-debug.apk" "Downloader-debug.apk" >nul
echo Done: %~dp0Downloader-debug.apk

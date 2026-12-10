@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
setlocal
cd /d "%~dp0"

set "PY=%~dp0.tools\python\python.exe"
if not exist "%PY%" set "PY=python"
set "PATH=%~dp0.tools\android-sdk\platform-tools;%PATH%"

echo ============================================
echo   查看手机与眼镜状态
echo ============================================
echo.
"%PY%" frames_ble_reconnect.py scan
echo.
pause

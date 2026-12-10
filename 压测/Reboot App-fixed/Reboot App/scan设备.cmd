@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=C:\Users\Administrator\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not exist "%PY%" set "PY=python"

echo ============================================
echo   Scan phones and Bluetooth devices
echo ============================================
echo.
"%PY%" frames_ble_reconnect.py scan
echo.
pause

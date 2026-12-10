@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY=C:\Users\Administrator\.workbuddy\binaries\python\versions\3.13.12\python.exe"
if not exist "%PY%" set "PY=python"

echo ============================================
echo   DPVR Frame - APP RESTART + UI CONNECT test [G3 0603]
echo ============================================
echo.
echo   Wake up glasses, make sure App shows connected.
echo   Do NOT touch the phone during the test.
echo.
"%PY%" frames_ble_reconnect.py run --package com.dpvr.frames.android --glasses 0603 --rounds 1000 --out runs --hci-bugreport
echo.
echo   Done. Opening report folder...
start "" "runs"
echo.
pause

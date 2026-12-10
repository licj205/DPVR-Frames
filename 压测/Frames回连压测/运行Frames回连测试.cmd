@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
setlocal
cd /d "%~dp0"

rem 优先用包内自带的 Python 和 adb，找不到再退回系统 PATH
set "PY=%~dp0.tools\python\python.exe"
if not exist "%PY%" set "PY=python"
set "PATH=%~dp0.tools\android-sdk\platform-tools;%PATH%"

echo ============================================
echo   DPVR Frame 回连压测（每轮强杀 App 再启动）
echo ============================================
echo.
echo   运行前请确认：
echo     1. 手机 USB 已连接、已允许调试
echo     2. App 首页显示眼镜已连接（眼镜名 + 电量）
echo     3. 眼镜已开机，测试期间不要碰手机
echo.
echo   轮数请在 config.txt 里改 rounds=，不要改本文件
echo.

"%PY%" frames_ble_reconnect.py run --out runs --hci-bugreport
set "RC=%ERRORLEVEL%"

echo.
if not "%RC%"=="0" (
  echo   本次没有全部通过（退出码 %RC%），请看上面每轮输出和 runs 里的报告。
) else (
  echo   本次全部通过。
)
if exist "runs" (
  echo   正在打开报告目录 runs ...
  start "" "runs"
)
echo.
pause

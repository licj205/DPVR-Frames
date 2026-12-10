@echo off
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
setlocal
cd /d "%~dp0"

set "PY=%~dp0.tools\python\python.exe"
set "PYNOTE=包内自带"
if not exist "%PY%" (
  set "PY=python"
  set "PYNOTE=系统 PATH"
)
set "ADB=%~dp0.tools\android-sdk\platform-tools\adb.exe"
set "ADBNOTE=包内自带"
if not exist "%ADB%" (
  set "ADB=adb"
  set "ADBNOTE=系统 PATH"
)

echo ============================================
echo   回连压测 - 环境检查
echo ============================================
echo.

echo [1/3] Python
"%PY%" -V >nul 2>nul
if errorlevel 1 goto PY_MISS
echo        OK（%PYNOTE%）
"%PY%" -V
goto ADB_CHECK
:PY_MISS
echo        缺失！没有找到可用的 Python
echo        本包应自带 .tools\python，若缺失说明压缩包没解压完整。
set "FAIL=1"

:ADB_CHECK
echo.
echo [2/3] adb
"%ADB%" version >nul 2>nul
if errorlevel 1 goto ADB_MISS
echo        OK（%ADBNOTE%）
"%ADB%" version | findstr /i "Android Debug Bridge"
goto DEV_CHECK
:ADB_MISS
echo        缺失！没有找到 adb
echo        本包应自带 .tools\android-sdk\platform-tools\adb.exe。
set "FAIL=1"

:DEV_CHECK
echo.
echo [3/3] 手机
"%ADB%" devices
echo.
echo        手机出现在上面且状态是 device 才算连上；
echo        显示 unauthorized 时，请在手机上点「允许 USB 调试」。

echo.
echo ============================================
if defined FAIL (
  echo 环境不完整，请重新解压完整压缩包后再试。
) else (
  echo 环境检查通过。下一步：双击「运行Frames回连测试.cmd」。
)
echo ============================================
echo.
pause

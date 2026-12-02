@echo off
cd /d "%~dp0"
set PY=%~dp0.venv\Scripts\python.exe
if exist "%PY%" goto READY
set PY=python
:READY
"%PY%" launch.py %*
if errorlevel 1 pause

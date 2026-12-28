@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Missing .venv. See README.md
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -X utf8 -u tools\local_algorithms.py --cloud
if errorlevel 1 pause

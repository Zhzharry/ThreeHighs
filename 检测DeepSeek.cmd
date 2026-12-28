@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Missing .venv. See README.md
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -X utf8 -u tools\deepseek_smoke.py
set "result=%errorlevel%"
if /i not "%~1"=="--no-pause" pause
exit /b %result%

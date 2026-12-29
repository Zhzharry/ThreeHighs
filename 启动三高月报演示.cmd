@echo off
setlocal
cd /d "%~dp0"
if not exist "backend\storage\month-preview\ready.json" (
  ".venv\Scripts\python.exe" -X utf8 -u tools\seed_month.py
  if errorlevel 1 (
    pause
    exit /b 1
  )
)
".venv\Scripts\python.exe" -X utf8 -u tools\local_algorithms.py --month
if errorlevel 1 pause

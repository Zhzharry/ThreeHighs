@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -Command "$ErrorActionPreference='Stop'; $s=Get-NetTCPConnection -State Listen -LocalPort 46813 -LocalAddress 127.0.0.1 -ErrorAction SilentlyContinue; if($s){$proc=Get-CimInstance Win32_Process -Filter ('ProcessId='+$s.OwningProcess); $probe=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:46813/api/v1/health' -TimeoutSec 5; if($probe.Headers['X-Preview-Mode'] -ne 'month' -or $proc.Name -ne 'python.exe' -or $proc.CommandLine -notmatch 'tools[\\/]local_algorithms\.py.+--month'){throw 'Port in use by a different service.'}; Stop-Process -Id $proc.ProcessId -ErrorAction Stop; Start-Sleep -Seconds 2}"
if errorlevel 1 (
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -X utf8 -u tools\local_algorithms.py
if errorlevel 1 pause

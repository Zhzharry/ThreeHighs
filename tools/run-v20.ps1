param([int]$Rounds = 2, [switch]$Cloud, [switch]$Browser, [switch]$Docker)
$ErrorActionPreference = 'Stop'
if ($Rounds -lt 1 -or $Rounds -gt 10) { throw "Use 1 to 10 rounds" }
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$python = (Resolve-Path .venv\Scripts\python.exe).Path
$env:Path = (Split-Path -Parent $python) + ';' + $env:Path
$env:PYTHONUTF8 = '1'
function Invoke-CheckedTest {
    param([string]$Program, [string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program $Arguments failed ($LASTEXITCODE)" }
}
for ($i=1; $i -le $Rounds; $i++) {
    Write-Host "=== V2.0 round $i / $Rounds ==="
    Push-Location backend
    try { Invoke-CheckedTest $python @('-m','pytest','tests','integration_tests','--tb=short','-q') }
    finally { Pop-Location }
    Invoke-CheckedTest $python @('tools/http_contract_v20.py')
    Invoke-CheckedTest $python @('tools/local_algorithms.py','--check')
    foreach ($name in @('compile','pages','native')) {
        Invoke-CheckedTest 'npm.cmd' @('run',"test:$name")
    }
    foreach ($name in @('food-mini','food-web','native-nutrition')) {
        Invoke-CheckedTest 'node' @("tools/test-$name.cjs")
    }
    if ($Browser) {
        Invoke-CheckedTest 'node' @('tools/test-web.cjs')
        Invoke-CheckedTest 'node' @('tools/test-browser-food.cjs')
    }
}
if ($Cloud) { Invoke-CheckedTest $python @('tools/deepseek_smoke.py') }
if ($Docker) { Invoke-CheckedTest 'powershell.exe' @('-NoProfile','-File','tools/verify-docker.ps1') }
Write-Host "Selected test suites completed"

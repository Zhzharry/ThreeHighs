param([ValidateRange(1,10)][int]$Rounds = 2, [switch]$Browser, [switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
function Invoke-CheckedSuite {
    param([string]$Program,[string[]]$Arguments)
    & $Program @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Program $Arguments failed ($LASTEXITCODE)" }
}
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$vars = @('Path','PYTHONUTF8','PYTHONPATH','PYTEST_DISABLE_PLUGIN_AUTOLOAD','ENABLE_SEMANTIC','ENABLE_TABLE_OCR','DEEPSEEK_API_KEY','TEST_WIDTH')
$before = @{}
foreach ($name in $vars) { $before[$name] = [Environment]::GetEnvironmentVariable($name,'Process') }
try {
    $python = (Resolve-Path .venv\Scripts\python.exe).Path
    $env:Path = (Split-Path -Parent $python) + ';' + $env:Path
    $env:PYTHONUTF8 = '1'
    $env:PYTHONPATH = (Resolve-Path backend).Path
    $env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
    $env:ENABLE_SEMANTIC = '1'
    $env:ENABLE_TABLE_OCR = '1'
    $env:DEEPSEEK_API_KEY = ''
    foreach ($model in @('bge/encoder.onnx','bge/tokenizer.json','pp/inference.json','pp/inference.pdiparams','pp/inference.yml')) {
        if (!(Test-Path -LiteralPath "backend/storage/models/$model" -PathType Leaf)) {
            throw 'Missing models. Run tools/prepare_models.py first.'
        }
    }
    $checks = Get-Content tools/model-sources.sha256.json -Raw | ConvertFrom-Json
    foreach ($entry in $checks.PSObject.Properties) {
        if ((Get-FileHash -LiteralPath ("backend/storage/models/"+$entry.Name) -Algorithm SHA256).Hash -ne $entry.Value) {
            throw "Unexpected model source hash for $($entry.Name)"
        }
    }
    Invoke-CheckedSuite $python @('-m','pip','check')
    Invoke-CheckedSuite $python @('tools/local_algorithms.py','--check')
    if ($CheckOnly) { return }
    for ($i=1; $i -le $Rounds; $i++) {
        Write-Host "V2.1 validation $i / $Rounds"
        Invoke-CheckedSuite $python @('-m','pytest','backend/tests','backend/integration_tests','--tb=short','-q','-rs')
        Invoke-CheckedSuite $python @('tools/http_contract_v20.py')
        foreach ($name in @('compile','pages','native')) {
            Invoke-CheckedSuite 'npm.cmd' @('run',"test:$name")
        }
        foreach ($name in @('food-mini','food-web','native-nutrition')) {
            Invoke-CheckedSuite 'node' @("tools/test-$name.cjs")
        }
        Invoke-CheckedSuite 'node' @('tools/test-native-flow.cjs','--mock-ai')
        if ($Browser) {
            Invoke-CheckedSuite 'node' @('tools/test-browser-food.cjs')
            foreach ($width in @('390','1280')) {
                $env:TEST_WIDTH=$width
                Invoke-CheckedSuite 'node' @('tools/test-web.cjs')
            }
        }
    }
} finally {
    foreach ($name in $vars) { [Environment]::SetEnvironmentVariable($name,$before[$name],'Process') }
    Pop-Location
}

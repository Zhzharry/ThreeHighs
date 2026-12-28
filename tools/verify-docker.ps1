$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$env:CONTRACT_STACK = 'threehighs-check-' + [guid]::NewGuid().ToString('N').Substring(0,12)
$env:API_HOST_PORT = '25000'
$env:MYSQL_HOST_PORT = '23308'
$env:WEB_HOST_PORT = '28088'
$env:PYTHONUTF8 = '1'
$env:DATABASE_URL = 'mysql+pymysql://three_high_app:app-password@mysql:3306/three_high_health'
$env:MYSQL_USER = 'three_high_app'
$env:MYSQL_PASSWORD = 'app-password'
$env:WECHAT_LOGIN_MODE = 'mock'
$env:WECHAT_MOCK_OPENID = 'demo-openid'
$env:ADMIN_PASSWORD = 'admin123'
$env:ADMIN_USERNAME = 'admin'
$env:SEED_DEMO = 'true'
$env:INSTALL_OCR = 'true'
$env:HEALTH_CONSENT_REQUIRED = 'true'
$env:TOKEN_VERSION_REQUIRED = 'true'
$env:APP_ENV = 'testing'
$env:ALLOW_TEST_CLOSURE = 'true'
$env:RATELIMIT_STORAGE_URI = 'redis://redis:6379/0'
$env:CORS_ORIGINS = 'http://127.0.0.1:28088'
try {
    $env:DEEPSEEK_API_KEY = ''
    docker compose -p $env:CONTRACT_STACK up -d --build --wait --wait-timeout 150 backend-api frontend-preview
    if ($LASTEXITCODE) { throw 'isolated stack unavailable' }
    if ((Invoke-WebRequest -Uri 'http://127.0.0.1:28088/').StatusCode -ne 200) {throw 'preview unavailable'}
    .\.venv\Scripts\python.exe tools/docker_contract.py
    if ($LASTEXITCODE) {
        docker compose -p $env:CONTRACT_STACK logs --tail 22 backend-api
        throw 'contract failed'
    }
} finally {
    docker compose -p $env:CONTRACT_STACK down
}

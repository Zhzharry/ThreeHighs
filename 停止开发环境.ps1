$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:API_HOST_PORT = '15000'
$env:WEB_HOST_PORT = '18088'
$env:MYSQL_HOST_PORT = '13308'
docker compose -p threehighs-validation stop
if ($LASTEXITCODE) { throw '请检查 Docker Desktop 状态与端口占用。' }

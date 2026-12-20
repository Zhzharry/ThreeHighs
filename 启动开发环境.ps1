$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:API_HOST_PORT = '15000'
$env:WEB_HOST_PORT = '18088'
$env:MYSQL_HOST_PORT = '13308'
docker compose -p threehighs-validation up -d --build --wait --wait-timeout 180
if ($LASTEXITCODE) { throw '请检查 Docker Desktop 状态与端口占用。' }
$check = Invoke-RestMethod -Uri 'http://127.0.0.1:15000/api/v1/health' -TimeoutSec 8
if ($check.data.status -ne 'ready') { throw '后端尚未就绪' }
Write-Host '网页预览 http://127.0.0.1:18088/'
Write-Host '管理员端 http://127.0.0.1:18088/admin.html'
Write-Host '请在微信开发者工具中导入当前项目根目录。'

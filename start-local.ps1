$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$python = Join-Path $project '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) {
    throw '请先按照 README.md 安装项目 Python 环境。'
}
if (-not (Test-Path -LiteralPath (Join-Path $project 'frontend\dist\index.html'))) {
    throw '请先在 frontend 目录执行 pnpm build。'
}
$env:WORKBENCH_DATA = Join-Path $project 'local-data'
$env:WORKBENCH_PRODUCTION = '0'
$health = 'http://127.0.0.1:8000/api/health'
try { $running = (Invoke-RestMethod -Uri $health -TimeoutSec 2).status -eq 'ok' } catch { $running = $false }
if (-not $running) {
    $logs = Join-Path $project 'local-data'
    New-Item -ItemType Directory -Path $logs -Force | Out-Null
    Start-Process -FilePath $python -ArgumentList '-m','uvicorn','backend.app:app','--host','127.0.0.1','--port','8000' -WorkingDirectory $project -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logs 'server.log') -RedirectStandardError (Join-Path $logs 'server-error.log')
    for ($attempt=0; $attempt -lt 40; $attempt++) {
        Start-Sleep -Milliseconds 500
        try { if ((Invoke-RestMethod -Uri $health -TimeoutSec 2).status -eq 'ok') { $running = $true; break } } catch { }
    }
}
if (-not $running) { throw '服务启动失败，请查看 local-data/server-error.log。' }
Start-Process 'http://127.0.0.1:8000/'

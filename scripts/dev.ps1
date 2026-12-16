# 一键启动：API + Worker + Scheduler + 前端 dev
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root '.venv\Scripts\python.exe'
$backend = Join-Path $root 'backend'
$web = Join-Path $root 'vben\apps\web-antd'
$logDir = Join-Path $root 'logs'
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

if (-not (Test-Path $py)) { throw "未找到 venv：$py（先执行 python -m venv .venv 并安装 backend\requirements.txt）" }

$env:SPIDER_DATA_DIR = Join-Path $backend 'var'
$env:PYTHONUTF8 = '1'

Write-Host '[1/4] API  http://127.0.0.1:8000' -ForegroundColor Cyan
Start-Process -FilePath $py -ArgumentList '-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8000' `
  -WorkingDirectory $backend -WindowStyle Hidden `
  -RedirectStandardOutput (Join-Path $logDir 'api.log') -RedirectStandardError (Join-Path $logDir 'api.err.log')

Write-Host '[2/4] Worker' -ForegroundColor Cyan
Start-Process -FilePath $py -ArgumentList '-m','app.tasks.worker' `
  -WorkingDirectory $backend -WindowStyle Hidden `
  -RedirectStandardOutput (Join-Path $logDir 'worker.log') -RedirectStandardError (Join-Path $logDir 'worker.err.log')

Write-Host '[3/4] Scheduler' -ForegroundColor Cyan
Start-Process -FilePath $py -ArgumentList '-m','app.tasks.scheduler' `
  -WorkingDirectory $backend -WindowStyle Hidden `
  -RedirectStandardOutput (Join-Path $logDir 'scheduler.log') -RedirectStandardError (Join-Path $logDir 'scheduler.err.log')

Write-Host '[4/4] Web  http://127.0.0.1:5666' -ForegroundColor Cyan
Start-Process -FilePath 'node' -ArgumentList '..\..\node_modules\vite\bin\vite.js','--mode','development','--port','5666' `
  -WorkingDirectory $web -WindowStyle Hidden `
  -RedirectStandardOutput (Join-Path $logDir 'web.log') -RedirectStandardError (Join-Path $logDir 'web.err.log')

Start-Sleep -Seconds 8
Write-Host ''
Write-Host '就绪：' -ForegroundColor Green
Write-Host '  前端  http://127.0.0.1:5666   (admin / admin123)'
Write-Host '  接口  http://127.0.0.1:8000/docs'
Write-Host "  日志  $logDir"

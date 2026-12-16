# 停止本项目的 API / Worker / Scheduler / 前端
$root = Split-Path -Parent $PSScriptRoot
$venvMarker = Join-Path $root '.venv\Scripts\python.exe'

foreach ($port in 8000, 5666) {
  Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue |
    Select-Object -ExpandProperty OwningProcess -Unique |
    ForEach-Object {
      try { Stop-Process -Id $_ -Force; Write-Host "已停止端口 $port 上的进程 $_" } catch { }
    }
}

Get-Process python, node -ErrorAction SilentlyContinue |
  Where-Object { $_.Path -and ($_.Path -eq $venvMarker -or $_.Path -like "*$root*") } |
  ForEach-Object {
    try { Stop-Process -Id $_.Id -Force; Write-Host "已停止进程 $($_.Id) $($_.Path)" } catch { }
  }

Write-Host '完成。'

# Start the school server. Other PCs on the school network can open http://<this-pc-ip>:8000
# Usage: powershell -ExecutionPolicy Bypass -File scripts\start.ps1 [-Lan]
param([switch]$Lan, [int]$Port = 8000)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location (Join-Path $root "backend")
$py = Join-Path (Get-Location) ".venv\Scripts\python.exe"
& $py -m alembic upgrade head
$hostIp = if ($Lan) { "0.0.0.0" } else { "127.0.0.1" }
Write-Host "Server: http://localhost:$Port  (Ctrl+C to stop)" -ForegroundColor Green
& $py -m uvicorn app.main:app --host $hostIp --port $Port

# One-time developer setup on Windows: Python venv, packages, database migrations, frontend build.
# Usage (from the project root):  powershell -ExecutionPolicy Bypass -File scripts\setup-dev.ps1 [-Demo]
param([switch]$Demo)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location (Join-Path $root "backend")

if (-not (Test-Path ".venv")) { python -m venv .venv }
$py = Join-Path (Get-Location) ".venv\Scripts\python.exe"
& $py -m pip install --upgrade pip | Out-Null
# Windows Smart App Control can block SQLAlchemy's compiled extensions; the pure-Python build is equivalent.
$env:DISABLE_SQLALCHEMY_CEXT = "1"
& $py -m pip install --no-binary sqlalchemy -r requirements.txt
Remove-Item Env:DISABLE_SQLALCHEMY_CEXT

# Migrations only ever ADD to the schema; they never drop existing school data.
& $py -m alembic upgrade head
if ($Demo) { & $py -m app.seed }

Set-Location (Join-Path $root "frontend")
npm install --no-audit --no-fund
npm run build
Write-Host "`nSetup complete. Start the server with scripts\start.ps1" -ForegroundColor Green

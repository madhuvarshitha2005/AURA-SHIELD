# AURA-SHIELD - one-command start (Windows PowerShell)
#   First time:  .\run.ps1 -Setup      (creates venv, installs packages, builds data + model + frontend)
#   Afterwards:  .\run.ps1             (starts the app on http://localhost:8000)
param([switch]$Setup)
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\python.exe"

if ($Setup -or -not (Test-Path $py)) {
    Write-Host "== Creating virtual environment" -ForegroundColor Cyan
    if (-not (Test-Path $py)) { py -3 -m venv (Join-Path $root ".venv") }
    & $py -m pip install --upgrade pip
    & $py -m pip install -r (Join-Path $root "backend\requirements.txt")

    Write-Host "== Fetching police stations / hospitals from OpenStreetMap" -ForegroundColor Cyan
    & $py (Join-Path $root "ml\fetch_resources.py")
    Write-Host "== Generating incident dataset" -ForegroundColor Cyan
    & $py (Join-Path $root "ml\generate_data.py")
    Write-Host "== Training and evaluating ML models" -ForegroundColor Cyan
    & $py (Join-Path $root "ml\train.py")

    Write-Host "== Building frontend" -ForegroundColor Cyan
    Push-Location (Join-Path $root "frontend")
    npm install
    npm run build
    Pop-Location
}

Write-Host "== Starting AURA-SHIELD on http://localhost:8000  (API docs: /docs)" -ForegroundColor Green
Push-Location (Join-Path $root "backend")
& $py -m uvicorn app.main:app --host 127.0.0.1 --port 8000
Pop-Location

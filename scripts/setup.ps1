# ─────────────────────────────────────────────────────────────
#  AI Marketing OS — one-time setup (Windows / PowerShell)
#  Installs backend + frontend dependencies and prepares .env files.
#  Run from the project root:   .\scripts\setup.ps1
# ─────────────────────────────────────────────────────────────
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

Write-Host "`n=== AI Marketing OS setup ===" -ForegroundColor Cyan

# ---- Backend ----
Write-Host "`n[1/4] Installing backend (core) dependencies..." -ForegroundColor Yellow
Set-Location "$root\backend"
python -m pip install -r requirements.txt

Write-Host "`n[2/4] Preparing backend .env..." -ForegroundColor Yellow
if (-not (Test-Path "$root\backend\.env")) {
    Copy-Item "$root\backend\.env.example" "$root\backend\.env"
    Write-Host "  Created backend\.env from template — ADD YOUR API KEYS THERE." -ForegroundColor Green
} else {
    Write-Host "  backend\.env already exists (left untouched)." -ForegroundColor Green
}

# ---- Frontend ----
Write-Host "`n[3/4] Installing frontend dependencies (npm)..." -ForegroundColor Yellow
Set-Location "$root\frontend"
npm install

Write-Host "`n[4/4] Preparing frontend .env.local..." -ForegroundColor Yellow
if (-not (Test-Path "$root\frontend\.env.local")) {
    "NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1" | Out-File -Encoding utf8 "$root\frontend\.env.local"
    Write-Host "  Created frontend\.env.local" -ForegroundColor Green
} else {
    Write-Host "  frontend\.env.local already exists." -ForegroundColor Green
}

Set-Location $root
Write-Host "`n✔ Setup complete." -ForegroundColor Green
Write-Host "  • Add your keys in  backend\.env  (GEMINI_API_KEY at minimum)."
Write-Host "  • Optional Video Studio:  cd backend; pip install -r requirements-media.txt"
Write-Host "  • Start everything:  .\scripts\dev.ps1`n"

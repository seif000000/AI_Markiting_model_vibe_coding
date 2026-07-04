# ─────────────────────────────────────────────────────────────
#  Launch backend + frontend together, each in its own window.
#  Run from the project root:   .\scripts\dev.ps1
# ─────────────────────────────────────────────────────────────
$root = Split-Path -Parent $PSScriptRoot

Write-Host "Starting backend + frontend in separate windows..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-File", "$root\scripts\start-backend.ps1"
Start-Sleep -Seconds 2
Start-Process powershell -ArgumentList "-NoExit", "-File", "$root\scripts\start-frontend.ps1"

Write-Host "`n  Backend  → http://localhost:8000/docs" -ForegroundColor Green
Write-Host "  Frontend → http://localhost:3000`n" -ForegroundColor Green
Write-Host "Close the two new windows to stop the servers."

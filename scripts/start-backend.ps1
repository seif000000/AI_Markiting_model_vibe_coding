# Start the FastAPI backend on http://localhost:8000
$root = Split-Path -Parent $PSScriptRoot
Set-Location "$root\backend"
Write-Host "Backend → http://localhost:8000  (docs: /docs)" -ForegroundColor Cyan
python -m uvicorn app.main:app --reload --port 8000

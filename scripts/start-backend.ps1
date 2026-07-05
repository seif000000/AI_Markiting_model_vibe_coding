# Start the FastAPI backend on http://localhost:8000
$root = Split-Path -Parent $PSScriptRoot
Set-Location "$root\backend"

# Prefer the Python 3.10 venv (required for the Video Studio — edge-tts/whisper/
# moviepy don't work on the system's Python 3.9.0). Fall back to system python.
$venvPy = "$root\backend\.venv310\Scripts\python.exe"
if (Test-Path $venvPy) {
    $py = $venvPy
    Write-Host "Using Python 3.10 venv (video enabled)" -ForegroundColor DarkGray
} else {
    $py = "python"
    Write-Host "WARNING: .venv310 not found - video render disabled on Python 3.9." -ForegroundColor Yellow
    Write-Host "  Create it: py -3.10 -m venv .venv310; .\.venv310\Scripts\pip install -r requirements.txt -r requirements-media.txt" -ForegroundColor Yellow
}

Write-Host "Backend -> http://localhost:8000  (docs: /docs)" -ForegroundColor Cyan
& $py -m uvicorn app.main:app --reload --port 8000

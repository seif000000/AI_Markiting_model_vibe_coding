# Start the Next.js dashboard on http://localhost:3000
$root = Split-Path -Parent $PSScriptRoot
Set-Location "$root\frontend"
Write-Host "Frontend → http://localhost:3000" -ForegroundColor Cyan
npm run dev

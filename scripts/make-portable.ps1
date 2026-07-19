# ═══════════════════════════════════════════════════════════════════════════
#  Build a fully self-contained PORTABLE bundle (.zip) of the whole app.
#
#  The output runs on ANY Windows 64-bit machine with NOTHING pre-installed —
#  no Python, no Node, no model downloads. Everything is inside the folder:
#  the Python env, a bundled Python + Node runtime, the Whisper models, the
#  frontend build, ffmpeg and the tunnel tool.
#
#  Usage (from the project root):
#     .\scripts\make-portable.ps1
#  Options:
#     -SkipZip       build the portable folder but don't compress it
#     -SkipRebuild   don't rebuild the frontend (use the existing .next)
#     -OutDir <path> where to put the result (default: .\dist)
#
#  NOTE: the result is ~5-6 GB. Building needs ~12 GB free (folder + zip).
#        Your secrets (backend\.env) are NEVER included — the bundle makes a
#        fresh one and a new SECRET_KEY on first run.
# ═══════════════════════════════════════════════════════════════════════════
param(
    [switch]$SkipZip,
    [switch]$SkipRebuild,
    [string]$OutDir
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$venvPy = "$root\backend\.venv310\Scripts\python.exe"
if (-not $OutDir) { $OutDir = "$root\dist" }
$stage = "$OutDir\AI-Marketing-OS"          # the portable folder
$zip   = "$OutDir\AI-Marketing-OS-Portable.zip"

function Step($m){ Write-Host "`n▶ $m" -ForegroundColor Cyan }
function Ok($m){ Write-Host "  ✔ $m" -ForegroundColor Green }
function Die($m){ Write-Host "`n✖ $m" -ForegroundColor Red; exit 1 }

Write-Host "`n=== Building the portable bundle ===" -ForegroundColor Magenta

# ── 0. Pre-flight — the heavy pieces must already exist ─────────────────────
Step "Checking the build inputs are present"
if (-not (Test-Path $venvPy))                     { Die "backend\.venv310 missing — run START-SERVER.bat once first to build it." }
if (-not (Test-Path "$root\backend\models\whisper")) { Die "Whisper models missing (backend\models\whisper) — run a caption job once so they download." }
if (-not (Test-Path "$root\frontend\node_modules")){ Die "frontend\node_modules missing — run START-SERVER.bat once first." }
if (-not (Test-Path "$root\backend\ffmpeg.exe"))  { Die "backend\ffmpeg.exe missing." }
Ok "Inputs present"

# ── 1. Bundle a base Python 3.10 runtime ────────────────────────────────────
Step "Bundling the Python runtime (runtime\python310)"
$basePrefix = (& $venvPy -c "import sys; print(sys.base_prefix)").Trim()
if (-not (Test-Path "$basePrefix\python.exe")) { Die "Can't find the base Python at '$basePrefix'." }
$pyRuntime = "$root\runtime\python310"
New-Item -ItemType Directory -Force -Path $pyRuntime | Out-Null
# Copy stdlib + DLLs but NOT the base site-packages (the venv has its own).
& robocopy $basePrefix $pyRuntime /E /MT:16 /R:1 /W:1 /XD "site-packages" "__pycache__" /NFL /NDL /NJH /NJS /NP | Out-Null
if (-not (Test-Path "$pyRuntime\python.exe")) { Die "Python runtime copy failed." }
Ok "Python runtime bundled"

# ── 2. Bundle a matching Node runtime ───────────────────────────────────────
Step "Bundling the Node runtime (runtime\node)"
$nodeRuntime = "$root\runtime\node"
if (-not (Test-Path "$nodeRuntime\node.exe")) {
    $nv = (& node -v).Trim().TrimStart('v')   # match the Node that built node_modules
    $nodeZipUrl = "https://nodejs.org/dist/v$nv/node-v$nv-win-x64.zip"
    $tmpZip = "$OutDir\_node.zip"
    New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
    Write-Host "  Downloading Node v$nv ..." -ForegroundColor DarkGray
    try { Invoke-WebRequest -Uri $nodeZipUrl -OutFile $tmpZip -UseBasicParsing }
    catch { Die "Couldn't download Node from $nodeZipUrl" }
    Expand-Archive -Path $tmpZip -DestinationPath "$OutDir\_node" -Force
    $inner = Get-ChildItem "$OutDir\_node" -Directory | Select-Object -First 1
    New-Item -ItemType Directory -Force -Path $nodeRuntime | Out-Null
    & robocopy $inner.FullName $nodeRuntime /E /NFL /NDL /NJH /NJS /NP | Out-Null
    Remove-Item $tmpZip, "$OutDir\_node" -Recurse -Force -ErrorAction SilentlyContinue
}
if (-not (Test-Path "$nodeRuntime\node.exe")) { Die "Node runtime bundle failed." }
Ok "Node runtime bundled"

# ── 3. cloudflared (tunnel) ─────────────────────────────────────────────────
Step "Ensuring the tunnel tool (bin\cloudflared.exe)"
$cf = "$root\bin\cloudflared.exe"
if (-not (Test-Path $cf) -or (Get-Item $cf).Length -lt 1MB) {
    New-Item -ItemType Directory -Force -Path "$root\bin" | Out-Null
    Invoke-WebRequest -Uri "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe" -OutFile $cf -UseBasicParsing
}
Ok "cloudflared ready"

# ── 4. Frontend production build ────────────────────────────────────────────
if (-not $SkipRebuild -or -not (Test-Path "$root\frontend\.next\BUILD_ID")) {
    Step "Building the frontend for production"
    Push-Location "$root\frontend"
    $env:PATH = "$nodeRuntime;" + $env:PATH
    $env:NEXT_PUBLIC_API_URL = "/api/v1"
    & npm run build
    $ok = ($LASTEXITCODE -eq 0)
    Pop-Location
    if (-not $ok) { Die "Frontend build failed." }
    Ok "Frontend built"
}

# ── 5. Stage a clean copy (NO secrets, NO junk) ─────────────────────────────
Step "Staging a clean copy (this takes a couple minutes)"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force -Path $stage | Out-Null
# /XD excludes dirs, /XF excludes files. backend\.env (secrets) is NEVER copied.
# Excluded: git, output, logs, RUNTIME storage (generated videos), the HF model
# cache (handled specially below — it uses symlinks that don't survive a move),
# build caches. Everything else (venv, node_modules, .next, runtime, bin) ships.
& robocopy $root $stage /E /MT:16 /R:1 /W:1 /NFL /NDL /NJH /NJS /NP `
    /XD "$root\.git" "$root\dist" "$root\logs" "$root\backend\storage" "$root\backend\models" `
        "$root\frontend\.next\cache" `
        "__pycache__" ".pytest_cache" ".mypy_cache" ".ruff_cache" ".cache" `
    /XF "$root\backend\.env" ".env.local" "*.pyc" "*.log" | Out-Null
# Safety: assert the secret file did NOT sneak in.
if (Test-Path "$stage\backend\.env") { Remove-Item "$stage\backend\.env" -Force }

# Models: ship a FLAT, symlink-free copy so nothing breaks when the folder is
# zipped and moved. The HF cache stores the model as blobs + snapshot SYMLINKS;
# copying those as-is either doubles the size or ships dead links. We resolve the
# snapshot to real files under models/whisper/<size>/ (what whisper_asr.py now
# prefers), plus the tiny face model.
Step "Packing the AI models (flat, portable)"
$wsrc = "$root\backend\models\whisper"
$repo = Get-ChildItem $wsrc -Directory -Filter "models--*faster-whisper-*" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($repo) {
    $size = ($repo.Name -replace '.*faster-whisper-', '')
    $snap = Get-ChildItem $repo.FullName -Recurse -Directory -Filter "snapshots" | Select-Object -First 1
    $rev  = Get-ChildItem $snap.FullName -Directory | Select-Object -First 1
    $flat = "$stage\backend\models\whisper\$size"
    New-Item -ItemType Directory -Force -Path $flat | Out-Null
    Get-ChildItem $rev.FullName -File | ForEach-Object {
        [System.IO.File]::Copy($_.FullName, (Join-Path $flat $_.Name), $true)  # follows the symlink → real bytes
    }
    Ok "Whisper '$size' packed flat ($([math]::Round(((Get-ChildItem $flat -File | Measure-Object Length -Sum).Sum)/1GB,2)) GB)"
} else {
    Write-Host "  ! No Whisper model cache found — captions will download it on first use." -ForegroundColor Yellow
}
if (Test-Path "$root\backend\models\face") {
    & robocopy "$root\backend\models\face" "$stage\backend\models\face" /E /NFL /NDL /NJH /NJS /NP | Out-Null
}
# A short readme at the root of the bundle.
@"
AI Marketing OS — نسخة محمولة (Portable)

طريقة التشغيل:
  1) دوس مرتين على  START-SERVER.bat
  2) استنى لحد ما يطلع اللينك
  3) ابعت اللينك لأي حد

مش محتاج تسطّب Python ولا Node ولا أي حاجة — كله جوه الفولدر.
التفاصيل الكاملة في  docs\RUN_AND_SHARE.md
"@ | Set-Content "$stage\اقرأني-README.txt" -Encoding UTF8
Ok "Staged at $stage"

# ── 6. Zip it ───────────────────────────────────────────────────────────────
if ($SkipZip) {
    Write-Host "`n✔ Portable folder ready (zip skipped): $stage" -ForegroundColor Green
    return
}
Step "Packing into a single .zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
# STORE (no compression): the bulk is the Whisper model + CUDA DLLs, which barely
# compress — deflating them would burn a huge amount of CPU for almost nothing.
# No-compression zip is disk-speed fast and still opens in Windows Explorer.
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory(
    $stage, $zip,
    [System.IO.Compression.CompressionLevel]::NoCompression,
    $false)   # false = don't nest under an extra top folder
if (-not (Test-Path $zip)) { Die "Zip creation failed." }
$gb = "{0:N2}" -f ((Get-Item $zip).Length/1GB)
Write-Host "`n═══════════════════════════════════════════════" -ForegroundColor Green
Write-Host "  ✅ Portable bundle ready — $gb GB" -ForegroundColor Green
Write-Host "     $zip" -ForegroundColor White
Write-Host "═══════════════════════════════════════════════" -ForegroundColor Green
Write-Host "  انقل الملف ده لأي جهاز Windows، فك الضغط، ودوس على START-SERVER.bat" -ForegroundColor DarkGray

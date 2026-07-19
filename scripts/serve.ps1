# ═══════════════════════════════════════════════════════════════════════════
#  AI Marketing OS — ONE-CLICK full server + public share link
#
#  Double-click  START-SERVER.bat  (or run this from the project root).
#  It will:
#    1. Auto-detect your GPU (NVIDIA → fast) or fall back to CPU — no config.
#    2. First run only: build the Python env + install everything.
#    3. Build the frontend for production and start backend + frontend together.
#    4. Open a secure public HTTPS link (Cloudflare tunnel) you can send anyone.
#
#  Switches:
#    -Rebuild      force a fresh frontend production build
#    -NoTunnel     run locally only (no public link) — http://localhost:3000
#    -SkipInstall  skip the dependency check (faster start once set up)
# ═══════════════════════════════════════════════════════════════════════════
param(
    [switch]$Rebuild,
    [switch]$NoTunnel,
    [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$venv = "$root\backend\.venv310"
$venvPy = "$venv\Scripts\python.exe"
$logs = "$root\logs"
$bin  = "$root\bin"
New-Item -ItemType Directory -Force -Path $logs, $bin | Out-Null

# Portable bundle? If a self-contained Python + Node runtime is shipped inside the
# folder (built by scripts\make-portable.ps1), use it — no install needed on this
# machine at all. A venv can't be moved between machines as-is (it points at the
# base Python by absolute path), so we re-point it at the bundled base every run,
# which makes it work no matter where the folder lives.
$portableRoot = "$root\runtime"
$portable = Test-Path "$portableRoot\python310\python.exe"
if ($portable) {
    # Re-point the bundled venv at the bundled base Python (this location, now).
    $cfg = "$venv\pyvenv.cfg"
    if (Test-Path $cfg) {
        @(
            "home = $portableRoot\python310",
            "include-system-site-packages = false",
            "version = 3.10.10",
            "executable = $portableRoot\python310\python.exe",
            "base-prefix = $portableRoot\python310",
            "base-exec-prefix = $portableRoot\python310",
            "base-executable = $portableRoot\python310\python.exe"
        ) | Set-Content $cfg -Encoding ascii
    }
    # Prefer the bundled Node/npm on PATH.
    if (Test-Path "$portableRoot\node\node.exe") {
        $env:PATH = "$portableRoot\node;" + $env:PATH
    }
}

# Processes we start — killed on exit.
$procs = @()

function Write-Step($msg) { Write-Host "`n▶ $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "  ✔ $msg" -ForegroundColor Green }
function Write-Warn2($msg){ Write-Host "  ! $msg" -ForegroundColor Yellow }
function Fail($msg) {
    Write-Host "`n✖ $msg" -ForegroundColor Red
    Write-Host "`nاقفل الشباك ده وبعد ما تظبط الحاجة اللي فوق شغّل تاني." -ForegroundColor Red
    exit 1
}

function Save-Utf8NoBom($path, $text) {
    # PS 5.1's Set-Content writes a UTF-8 BOM that python-dotenv chokes on. Write
    # clean UTF-8 (no BOM) so backend/.env parses correctly.
    [System.IO.File]::WriteAllText($path, $text, (New-Object System.Text.UTF8Encoding($false)))
}

function Wait-Url($url, $timeoutSec = 120) {
    for ($i = 0; $i -lt $timeoutSec; $i++) {
        try {
            $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 3
            if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 500) { return $true }
        } catch {
            # Any HTTP response (even 4xx) means the server is up.
            if ($_.Exception.Response) { return $true }
        }
        Start-Sleep -Seconds 1
    }
    return $false
}

Write-Host "`n═══════════════════════════════════════════════" -ForegroundColor Magenta
Write-Host "   AI Marketing OS — تشغيل السيرفر ومشاركته" -ForegroundColor Magenta
Write-Host "═══════════════════════════════════════════════" -ForegroundColor Magenta

# ── 0. Prerequisites ────────────────────────────────────────────────────────
if ($portable) {
    Write-Step "الوضع المحمول (Portable) — كل حاجة جوه الفولدر، مش محتاج تسطّب أي حاجة ✨"
    Write-Ok "Python + Node + الموديلز كلهم مبنيّين جوه"
} else {
Write-Step "بتأكد إن المتطلبات موجودة (Python 3.10 + Node)"
$has310 = $false
try { & py -3.10 -V *> $null; if ($LASTEXITCODE -eq 0) { $has310 = $true } } catch {}
if (-not (Test-Path $venvPy) -and -not $has310) {
    Fail "محتاج Python 3.10 متسطّب. نزّله من https://www.python.org/downloads/release/python-31011/ (اختار Add to PATH)."
}
$hasNode = $false
try { & node -v *> $null; if ($LASTEXITCODE -eq 0) { $hasNode = $true } } catch {}
if (-not $hasNode) {
    Fail "محتاج Node.js متسطّب. نزّله من https://nodejs.org (LTS)."
}
Write-Ok "المتطلبات تمام"
}

# ── 1. Backend env (first run installs everything) ──────────────────────────
if (-not $SkipInstall) {
    if (-not (Test-Path $venvPy)) {
        Write-Step "أول تشغيل: بجهّز بيئة Python وبنزّل المكتبات (ممكن تاخد شوية دقايق)"
        & py -3.10 -m venv "$root\backend\.venv310"
        if (-not (Test-Path $venvPy)) { Fail "فشل إنشاء بيئة Python." }
        & $venvPy -m pip install --upgrade pip | Out-Null
        Write-Host "  بنزّل مكتبات السيرفر الأساسية..." -ForegroundColor DarkGray
        & $venvPy -m pip install -r "$root\backend\requirements.txt"
        if ($LASTEXITCODE -ne 0) { Fail "فشل تثبيت متطلبات السيرفر." }
        Write-Host "  بنزّل مكتبات الفيديو/الصوت (كبيرة — مرة واحدة بس)..." -ForegroundColor DarkGray
        & $venvPy -m pip install -r "$root\backend\requirements-media.txt"
        if ($LASTEXITCODE -ne 0) { Write-Warn2 "متطلبات الفيديو مانزلتش كلها — الموقع هيشتغل بس استوديو الفيديو ممكن يبقى محدود." }

        # GPU acceleration wheels — only if an NVIDIA card is present (else skip the ~1.5GB).
        $gpu = $false
        try { & nvidia-smi *> $null; if ($LASTEXITCODE -eq 0) { $gpu = $true } } catch {}
        if ($gpu) {
            Write-Host "  لقيت كارت NVIDIA — بنزّل مكتبات تسريع الـ GPU (cuBLAS/cuDNN)..." -ForegroundColor DarkGray
            try { & $venvPy -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12 | Out-Null } catch {}
        }
        Write-Ok "بيئة Python جاهزة"
    }
} else {
    if (-not (Test-Path $venvPy)) { Fail "بيئة Python مش موجودة — شغّل من غير -SkipInstall أول مرة." }
}

# Pick the venv python if present, else system 3.10.
$py = if (Test-Path $venvPy) { $venvPy } else { "py -3.10" }

# ── 2. backend/.env (+ strong SECRET_KEY) ───────────────────────────────────
Write-Step "بجهّز إعدادات السيرفر (backend\.env)"
$envPath = "$root\backend\.env"
if (-not (Test-Path $envPath)) {
    Copy-Item "$root\backend\.env.example" $envPath
    Write-Warn2 "اتعمل backend\.env جديد — لو عايز الذكاء الاصطناعي (فيديو/محتوى) يشتغل حط مفاتيحك جواه."
}
# Generate a strong JWT secret if it's still the placeholder — CRITICAL before
# sharing publicly (a default secret = anyone can forge logins).
$content = Get-Content $envPath -Raw
$needKey = $true
if ($content -match '(?m)^SECRET_KEY=(.+)$') {
    $val = $Matches[1].Trim()
    if ($val.Length -ge 32 -and $val -notmatch 'change_me|CHANGE_ME') { $needKey = $false }
}
if ($needKey) {
    $newKey = (& $venvPy -c "import secrets; print(secrets.token_urlsafe(48))").Trim()
    if ($content -match '(?m)^SECRET_KEY=.*$') {
        $content = [regex]::Replace($content, '(?m)^SECRET_KEY=.*$', "SECRET_KEY=$newKey")
    } else {
        $content = $content.TrimEnd() + "`nSECRET_KEY=$newKey`n"
    }
    Save-Utf8NoBom $envPath $content
    Write-Ok "اتولّد مفتاح تأمين قوي (SECRET_KEY)"
} else {
    Write-Ok "مفتاح التأمين موجود وقوي"
}

# ── 3. GPU / CPU summary ────────────────────────────────────────────────────
Write-Step "بشوف الجهاز هيشتغل GPU ولا CPU"
try {
    $hw = & $venvPy -c "from app.core.hardware import detect_gpu, resolve_whisper_device as r; g=detect_gpu(); d=r(); print(('GPU: '+(g.name or 'NVIDIA')+' — CUDA '+('شغّال' if g.cuda_runtime else 'مش متاح')) if g.available else 'مفيش كارت NVIDIA — CPU'); print('Whisper: '+d[0]+'/'+d[1])" 2>$null
    if ($hw) { $hw -split "`n" | ForEach-Object { if ($_.Trim()) { Write-Ok $_.Trim() } } }
} catch { Write-Warn2 "مقدرتش أكشف الكارت — الموقع هيشتغل عادي وهيختار الأنسب لوحده." }

# ── 4. Frontend deps + production build ─────────────────────────────────────
if (-not $SkipInstall -and -not (Test-Path "$root\frontend\node_modules")) {
    Write-Step "بنزّل مكتبات الواجهة (npm install)"
    Push-Location "$root\frontend"
    & npm install
    Pop-Location
    if ($LASTEXITCODE -ne 0) { Fail "فشل npm install." }
}

$builtMarker = "$root\frontend\.next\BUILD_ID"
if ($Rebuild -or -not (Test-Path $builtMarker)) {
    Write-Step "ببني الواجهة للنسخة النهائية (production build)"
    Push-Location "$root\frontend"
    # Force the same-origin API base into the bundle. A dev .env.local (if present)
    # sets it to localhost:8000, which OUTRANKS .env.production in Next and would
    # break the shared link (visitors' browsers can't reach YOUR localhost). A real
    # process env var outranks every .env file, so this wins deterministically.
    $env:NEXT_PUBLIC_API_URL = "/api/v1"
    & npm run build
    $buildOk = ($LASTEXITCODE -eq 0)
    Pop-Location
    if (-not $buildOk) { Fail "فشل بناء الواجهة (next build). شوف الرسالة اللي فوق." }
    Write-Ok "الواجهة اتبنت"
} else {
    Write-Ok "الواجهة متبنية قبل كده (استعمل -Rebuild لو غيّرت حاجة)"
}

# ── 5. cloudflared (tunnel) ─────────────────────────────────────────────────
$cloudflared = "$bin\cloudflared.exe"
if (-not $NoTunnel -and -not (Test-Path $cloudflared)) {
    Write-Step "بنزّل أداة اللينك الآمن (cloudflared) — مرة واحدة بس"
    try {
        Invoke-WebRequest -Uri "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe" -OutFile $cloudflared -UseBasicParsing
        Write-Ok "cloudflared جاهز"
    } catch {
        Write-Warn2 "متقدرش أنزّل cloudflared — هشغّل محلي بس (من غير لينك للناس)."
        $NoTunnel = $true
    }
}

# ── 6. Start backend + frontend ─────────────────────────────────────────────
Write-Step "بشغّل السيرفر (باك + فرونت)"
# Free our ports first — if a previous run's window was closed with the X button
# (so cleanup didn't run), a stray server could still be holding 3000/8000 and
# the new run would fail to bind. This app owns these two ports.
foreach ($port in 3000, 8000) {
    try {
        Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
            ForEach-Object {
                Write-Warn2 "بقفل برنامج قديم كان شغّال على المنفذ $port"
                Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue
            }
    } catch {}
}
Start-Sleep -Milliseconds 500
$env:BACKEND_INTERNAL_URL = "http://127.0.0.1:8000"
$env:PORT = "3000"

$be = Start-Process -FilePath $venvPy `
    -ArgumentList @("-m","uvicorn","app.main:app","--host","127.0.0.1","--port","8000") `
    -WorkingDirectory "$root\backend" `
    -RedirectStandardOutput "$logs\backend.out.log" -RedirectStandardError "$logs\backend.err.log" `
    -NoNewWindow -PassThru
$procs += $be

$fe = Start-Process -FilePath "$env:ComSpec" `
    -ArgumentList @("/c","npm","run","start") `
    -WorkingDirectory "$root\frontend" `
    -RedirectStandardOutput "$logs\frontend.out.log" -RedirectStandardError "$logs\frontend.err.log" `
    -NoNewWindow -PassThru
$procs += $fe

Write-Host "  بستنى السيرفر يشتغل..." -ForegroundColor DarkGray
if (-not (Wait-Url "http://127.0.0.1:8000/" 120)) {
    Write-Warn2 "الباك اتأخر — شوف logs\backend.err.log"
}
if (-not (Wait-Url "http://127.0.0.1:3000/" 120)) {
    Fail "الفرونت مشتغلش — شوف logs\frontend.err.log"
}
Write-Ok "السيرفر شغّال محليًا على http://localhost:3000"

# ── 7. Public link ──────────────────────────────────────────────────────────
$publicUrl = $null
if (-not $NoTunnel) {
    Write-Step "بفتح اللينك العام (Cloudflare tunnel)"
    $tunOut = "$logs\tunnel.out.log"; $tunErr = "$logs\tunnel.err.log"
    Remove-Item $tunOut, $tunErr -ErrorAction SilentlyContinue
    $cf = Start-Process -FilePath $cloudflared `
        -ArgumentList @("tunnel","--no-autoupdate","--url","http://localhost:3000") `
        -RedirectStandardOutput $tunOut -RedirectStandardError $tunErr `
        -NoNewWindow -PassThru
    $procs += $cf
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Seconds 1
        $txt = Get-Content $tunOut, $tunErr -Raw -ErrorAction SilentlyContinue
        if ($txt -match 'https://[a-z0-9-]+\.trycloudflare\.com') { $publicUrl = $Matches[0]; break }
    }
    if (-not $publicUrl) { Write-Warn2 "اللينك العام اتأخر — بص في logs\tunnel.err.log. الموقع لسه شغّال محليًا." }
}

# ── 8. Done ─────────────────────────────────────────────────────────────────
Write-Host "`n═══════════════════════════════════════════════" -ForegroundColor Green
Write-Host "   ✅ الموقع شغّال!" -ForegroundColor Green
Write-Host "═══════════════════════════════════════════════" -ForegroundColor Green
Write-Host "  على جهازك:      http://localhost:3000" -ForegroundColor White
if ($publicUrl) {
    Write-Host "`n  🔗 اللينك اللي تبعته لأي حد:" -ForegroundColor Yellow
    Write-Host "     $publicUrl" -ForegroundColor Yellow
    Write-Host "`n  (اللينك ده شغّال طول ما الشباك ده مفتوح وجهازك شغّال)" -ForegroundColor DarkGray
} elseif (-not $NoTunnel) {
    Write-Host "`n  (اللينك العام مجاش — جرّب تقفل وتفتح تاني)" -ForegroundColor DarkGray
}
Write-Host "`n  عشان تقفل كله: اقفل الشباك ده أو اضغط Ctrl+C" -ForegroundColor DarkGray
Write-Host "  اللوجّات في مجلد: logs\" -ForegroundColor DarkGray

# ── 9. Keep alive + cleanup ─────────────────────────────────────────────────
try {
    while ($true) {
        Start-Sleep -Seconds 3
        if ($be.HasExited) { Write-Warn2 "الباك وقف — شوف logs\backend.err.log"; break }
        if ($fe.HasExited) { Write-Warn2 "الفرونت وقف — شوف logs\frontend.err.log"; break }
    }
} finally {
    Write-Host "`nبقفل السيرفر..." -ForegroundColor Yellow
    # taskkill /T kills the whole process TREE — npm→next→node and cmd children.
    foreach ($p in $procs) {
        if ($p) {
            try { & taskkill /PID $p.Id /T /F *> $null } catch {}
        }
    }
    # Belt-and-braces: npm can detach node such that the tree kill misses it and
    # port 3000 stays busy, blocking the NEXT run. Free our ports directly — this
    # is the reliable stop.
    foreach ($port in 3000, 8000) {
        try {
            Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
                ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
        } catch {}
    }
    Write-Host "تم إيقاف السيرفر." -ForegroundColor Yellow
}

# ===========================================================================
#  AI Marketing OS - ONE-CLICK full server + public share link
#
#  Double-click  START-SERVER.bat  (or run this from the project root).
#  It will:
#    1. Auto-detect your GPU (NVIDIA -> fast) or fall back to CPU - no config.
#    2. First run only: build the Python env + install everything.
#    3. Build the frontend for production and start backend + frontend together.
#    4. Open a secure public HTTPS link (Cloudflare tunnel) you can send anyone.
#
#  Switches:
#    -Rebuild      force a fresh frontend production build
#    -NoTunnel     run locally only (no public link) - http://localhost:3000
#    -SkipInstall  skip the dependency check (faster start once set up)
# ===========================================================================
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
# folder (built by scripts\make-portable.ps1), use it - no install needed on this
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

# Processes we start - killed on exit.
$procs = @()

function Write-Step($msg) { Write-Host "`n>> $msg" -ForegroundColor Cyan }
function Write-Ok($msg)   { Write-Host "   [OK] $msg" -ForegroundColor Green }
function Write-Warn2($msg){ Write-Host "   [!] $msg" -ForegroundColor Yellow }
function Fail($msg) {
    Write-Host "`n[ERROR] $msg" -ForegroundColor Red
    Write-Host "`nClose this window, fix the issue above, then run again." -ForegroundColor Red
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

Write-Host "`n===============================================" -ForegroundColor Magenta
Write-Host "   AI Marketing OS - start & share your server" -ForegroundColor Magenta
Write-Host "===============================================" -ForegroundColor Magenta

# -- 0. Prerequisites --------------------------------------------------------
if ($portable) {
    Write-Step "Portable mode - everything is inside the folder, nothing to install"
    Write-Ok "Python + Node + models are all bundled"
} else {
Write-Step "Checking prerequisites (Python 3.10 + Node)"
$has310 = $false
try { & py -3.10 -V *> $null; if ($LASTEXITCODE -eq 0) { $has310 = $true } } catch {}
if (-not (Test-Path $venvPy) -and -not $has310) {
    Fail "Python 3.10 is required. Get it from https://www.python.org/downloads/release/python-31011/ (tick 'Add to PATH')."
}
$hasNode = $false
try { & node -v *> $null; if ($LASTEXITCODE -eq 0) { $hasNode = $true } } catch {}
if (-not $hasNode) {
    Fail "Node.js is required. Get the LTS from https://nodejs.org"
}
Write-Ok "Prerequisites OK"
}

# -- 1. Backend env (first run installs everything) --------------------------
if (-not $SkipInstall) {
    if (-not (Test-Path $venvPy)) {
        Write-Step "First run: preparing the Python env + installing packages (may take a few minutes)"
        & py -3.10 -m venv "$root\backend\.venv310"
        if (-not (Test-Path $venvPy)) { Fail "Failed to create the Python env." }
        & $venvPy -m pip install --upgrade pip | Out-Null
        Write-Host "   Installing core server packages..." -ForegroundColor DarkGray
        & $venvPy -m pip install -r "$root\backend\requirements.txt"
        if ($LASTEXITCODE -ne 0) { Fail "Failed to install server requirements." }
        Write-Host "   Installing video/audio packages (large - one time only)..." -ForegroundColor DarkGray
        & $venvPy -m pip install -r "$root\backend\requirements-media.txt"
        if ($LASTEXITCODE -ne 0) { Write-Warn2 "Some video packages did not install - the site runs but Video Studio may be limited." }

        # GPU acceleration wheels - only if an NVIDIA card is present (else skip ~1.5GB).
        $gpu = $false
        try { & nvidia-smi *> $null; if ($LASTEXITCODE -eq 0) { $gpu = $true } } catch {}
        if ($gpu) {
            Write-Host "   NVIDIA GPU found - installing GPU acceleration libs (cuBLAS/cuDNN)..." -ForegroundColor DarkGray
            try { & $venvPy -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12 | Out-Null } catch {}
        }
        Write-Ok "Python env ready"
    }
} else {
    if (-not (Test-Path $venvPy)) { Fail "Python env not found - run once without -SkipInstall first." }
}

# Pick the venv python if present, else system 3.10.
$py = if (Test-Path $venvPy) { $venvPy } else { "py -3.10" }

# -- 2. backend/.env (+ strong SECRET_KEY) -----------------------------------
Write-Step "Preparing server settings (backend\.env)"
$envPath = "$root\backend\.env"
if (-not (Test-Path $envPath)) {
    Copy-Item "$root\backend\.env.example" $envPath
    Write-Warn2 "Created a new backend\.env - add your API keys inside it to enable the AI features (video/content)."
}
# Generate a strong JWT secret if it's still the placeholder - CRITICAL before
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
    Write-Ok "Generated a strong SECRET_KEY"
} else {
    Write-Ok "SECRET_KEY is present and strong"
}

# -- 3. GPU / CPU summary ----------------------------------------------------
Write-Step "Detecting GPU vs CPU"
try {
    $hw = & $venvPy -c "from app.core.hardware import detect_gpu, resolve_whisper_device as r; g=detect_gpu(); d=r(); print(('GPU: '+(g.name or 'NVIDIA')+' - CUDA '+('ready' if g.cuda_runtime else 'not available')) if g.available else 'No NVIDIA GPU - using CPU'); print('Whisper: '+d[0]+'/'+d[1])" 2>$null
    if ($hw) { $hw -split "`n" | ForEach-Object { if ($_.Trim()) { Write-Ok $_.Trim() } } }
} catch { Write-Warn2 "Could not detect the GPU - the app will run and pick the best option automatically." }

# -- 3b. Local AI brain (Ollama) ---------------------------------------------
# The LLM primary is Ollama (backend\.env DEFAULT_LLM_PROVIDER), so if it is not
# running the app has NO working AI at all - reels get planned as zero, exactly the
# outage of 2026-08-17. Start it here, from inside the project, with its models
# pinned to backend\models\ollama so nothing lands on the (full) C: drive.
# See docs\LOCAL_LLM_OLLAMA.md.
$ollamaExe = "$root\runtime\ollama\ollama.exe"
if (Test-Path $ollamaExe) {
    Write-Step "Starting the local AI brain (Ollama)"
    $env:OLLAMA_MODELS = "$root\backend\models\ollama"
    $env:HF_HOME       = "$root\backend\models\hf"
    $alreadyUp = $false
    try {
        Invoke-WebRequest -Uri "http://localhost:11434/api/tags" -TimeoutSec 3 -UseBasicParsing | Out-Null
        $alreadyUp = $true
    } catch {}
    if ($alreadyUp) {
        Write-Ok "Ollama is already running"
    } else {
        $ol = Start-Process -FilePath $ollamaExe -ArgumentList @("serve") `
            -WorkingDirectory "$root" `
            -RedirectStandardOutput "$logs\ollama.out.log" -RedirectStandardError "$logs\ollama.err.log" `
            -NoNewWindow -PassThru
        $procs += $ol
        if (Wait-Url "http://localhost:11434/api/tags" 60) {
            Write-Ok "Ollama is up (models: $root\backend\models\ollama)"
        } else {
            Write-Warn2 "Ollama did not come up - AI features will fail until it does."
        }
    }
    # The model the app is configured to use must actually be present.
    try {
        $tags = (Invoke-WebRequest -Uri "http://localhost:11434/api/tags" -TimeoutSec 5 -UseBasicParsing).Content
        $want = (Select-String -Path "$root\backend\.env" -Pattern '^OLLAMA_MODEL=(.+)$' |
                 Select-Object -First 1).Matches.Groups[1].Value.Trim()
        if ($want -and ($tags -notlike "*$want*")) {
            Write-Step "First run: downloading the AI model ($want) - this is a one-time ~5 GB download"
            & $ollamaExe pull $want
        }
        if ($want) { Write-Ok "AI model ready: $want" }
    } catch { Write-Warn2 "Could not verify the AI model - the app will report it if missing." }
} else {
    Write-Warn2 "Local AI (runtime\ollama) not installed - the app will fall back to the cloud provider."
}

# -- 4. Frontend deps + production build -------------------------------------
if (-not $SkipInstall -and -not (Test-Path "$root\frontend\node_modules")) {
    Write-Step "Installing frontend packages (npm install)"
    Push-Location "$root\frontend"
    & npm install
    Pop-Location
    if ($LASTEXITCODE -ne 0) { Fail "npm install failed." }
}

$builtMarker = "$root\frontend\.next\BUILD_ID"
if ($Rebuild -or -not (Test-Path $builtMarker)) {
    Write-Step "Building the frontend for production"
    Push-Location "$root\frontend"
    # Force the same-origin API base into the bundle. A dev .env.local (if present)
    # sets it to localhost:8000, which OUTRANKS .env.production in Next and would
    # break the shared link (visitors' browsers can't reach YOUR localhost). A real
    # process env var outranks every .env file, so this wins deterministically.
    $env:NEXT_PUBLIC_API_URL = "/api/v1"
    & npm run build
    $buildOk = ($LASTEXITCODE -eq 0)
    Pop-Location
    if (-not $buildOk) { Fail "Frontend build failed (next build). See the message above." }
    Write-Ok "Frontend built"
} else {
    Write-Ok "Frontend already built (use -Rebuild if you changed something)"
}

# -- 5. cloudflared (tunnel) -------------------------------------------------
$cloudflared = "$bin\cloudflared.exe"
if (-not $NoTunnel -and -not (Test-Path $cloudflared)) {
    Write-Step "Downloading the secure-link tool (cloudflared) - one time only"
    try {
        Invoke-WebRequest -Uri "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe" -OutFile $cloudflared -UseBasicParsing
        Write-Ok "cloudflared ready"
    } catch {
        Write-Warn2 "Could not download cloudflared - running locally only (no public link)."
        $NoTunnel = $true
    }
}

# -- 6. Start backend + frontend ---------------------------------------------
Write-Step "Starting the server (backend + frontend)"
# Free our ports first - if a previous run's window was closed with the X button
# (so cleanup didn't run), a stray server could still be holding 3000/8000 and
# the new run would fail to bind. This app owns these two ports.
foreach ($port in 3000, 8000) {
    try {
        Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
            ForEach-Object {
                Write-Warn2 "Stopping an old program still using port $port"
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

Write-Host "   Waiting for the server to come up..." -ForegroundColor DarkGray
if (-not (Wait-Url "http://127.0.0.1:8000/" 120)) {
    Write-Warn2 "Backend is slow to start - see logs\backend.err.log"
}
if (-not (Wait-Url "http://127.0.0.1:3000/" 120)) {
    Fail "Frontend did not start - see logs\frontend.err.log"
}
Write-Ok "Server is running locally at http://localhost:3000"

# -- 7. Public link ----------------------------------------------------------
$publicUrl = $null
if (-not $NoTunnel) {
    Write-Step "Opening the public link (Cloudflare tunnel)"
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
    if (-not $publicUrl) { Write-Warn2 "The public link is taking a while - check logs\tunnel.err.log. The site still works locally." }
}

# -- 8. Done -----------------------------------------------------------------
Write-Host "`n===============================================" -ForegroundColor Green
Write-Host "   [DONE] Your site is LIVE!" -ForegroundColor Green
Write-Host "===============================================" -ForegroundColor Green
Write-Host "   On this PC:   http://localhost:3000" -ForegroundColor White
if ($publicUrl) {
    Write-Host "`n   PUBLIC LINK (send this to anyone):" -ForegroundColor Yellow
    Write-Host "      $publicUrl" -ForegroundColor Yellow
    Write-Host "`n   (This link works while this window stays open and your PC is on.)" -ForegroundColor DarkGray
} elseif (-not $NoTunnel) {
    Write-Host "`n   (No public link yet - try closing and opening again.)" -ForegroundColor DarkGray
}
Write-Host "`n   To stop everything: close this window or press Ctrl+C" -ForegroundColor DarkGray
Write-Host "   Logs are in the folder: logs\" -ForegroundColor DarkGray

# -- 9. Keep alive + cleanup -------------------------------------------------
try {
    while ($true) {
        Start-Sleep -Seconds 3
        if ($be.HasExited) { Write-Warn2 "Backend stopped - see logs\backend.err.log"; break }
        if ($fe.HasExited) { Write-Warn2 "Frontend stopped - see logs\frontend.err.log"; break }
    }
} finally {
    Write-Host "`nStopping the server..." -ForegroundColor Yellow
    # taskkill /T kills the whole process TREE - npm->next->node and cmd children.
    foreach ($p in $procs) {
        if ($p) {
            try { & taskkill /PID $p.Id /T /F *> $null } catch {}
        }
    }
    # Belt-and-braces: npm can detach node such that the tree kill misses it and
    # port 3000 stays busy, blocking the NEXT run. Free our ports directly - this
    # is the reliable stop.
    foreach ($port in 3000, 8000) {
        try {
            Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue |
                ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }
        } catch {}
    }
    Write-Host "Server stopped." -ForegroundColor Yellow
}

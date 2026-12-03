# Stage slim runtime payload for Inno (no corpus, tests, docs dumps, .cursor).
param(
    [string]$RepoRoot = "",
    [string]$OutDir = "",
    [switch]$SkipAllowlistCheck
)
$ErrorActionPreference = "Stop"
if (-not $RepoRoot) { $RepoRoot = Split-Path -Parent $PSScriptRoot }
if (-not $OutDir) { $OutDir = Join-Path $RepoRoot "dist\stage\app" }

if (Test-Path $OutDir) { Remove-Item $OutDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

function Copy-Tree([string]$Rel) {
    $src = Join-Path $RepoRoot $Rel
    $dst = Join-Path $OutDir $Rel
    if (-not (Test-Path $src)) { return }
    New-Item -ItemType Directory -Force -Path (Split-Path $dst) | Out-Null
    if ((Get-Item $src).PSIsContainer) {
        & robocopy $src $dst /E /NFL /NDL /NJH /NJS /nc /ns /np `
            /XD "__pycache__" ".pytest_cache" "node_modules" ".git" `
            /XF "*.pyc" "*.pyo" ".env" "*.vhdx" "*.gguf" | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy failed for $Rel : $LASTEXITCODE" }
    } else {
        Copy-Item $src $dst -Force
    }
}

# Runtime trees
foreach ($d in @("apps", "modules", "rag", "configs", "alembic", "scripts")) {
    Copy-Tree $d
}

# packaging: only installer runtime pieces (not full dist/stage recursion)
$pkgDst = Join-Path $OutDir "packaging"
New-Item -ItemType Directory -Force -Path $pkgDst | Out-Null
foreach ($f in @(
        "install-from-setup.ps1",
        "release.json",
        "data-keep.txt",
        "README-SMARTSCREEN.txt",
        "payload-allowlist.txt",
        "stage-app.ps1",
        "test-payload.ps1",
        "build-installer.ps1",
        "rag5060.iss",
        "Register-Autostart.ps1",
        "FORCE_FAIL_HEALTH"
    )) {
    $p = Join-Path $RepoRoot "packaging\$f"
    if (Test-Path $p) { Copy-Item $p (Join-Path $pkgDst $f) -Force }
}

# Compose + root runtime files
foreach ($f in @(
        "docker-compose.yml",
        "docker-compose.bind.yml",
        "docker-compose.fastagg.yml",
        "docker-compose.images.yml",
        "docker-compose.external-db.yml",
        "docker-compose.external-qdrant.yml",
        "docker-compose.override.yml",
        ".env.example",
        "VERSION",
        "CHANGELOG.md",
        "README.md",
        "requirements.txt",
        "pyproject.toml",
        "models.lock.json",
        "alembic.ini",
        "THIRD_PARTY.md",
        "start.ps1", "start.bat",
        "stop.ps1", "stop.bat",
        "status.ps1", "status.bat",
        "start-fastagg.ps1",
        "stop-fastagg.ps1", "stop-fastagg.bat",
        "RAG5060-Setup.cmd"
    )) {
    Copy-Tree $f
}

# Optional tiny smoke fixtures at app/smoke (never auto-imported)
$smokeSrc = Join-Path $RepoRoot "packaging\smoke"
if (Test-Path $smokeSrc) {
    $smokeOut = Join-Path $OutDir "smoke"
    New-Item -ItemType Directory -Force -Path $smokeOut | Out-Null
    Copy-Item (Join-Path $smokeSrc "*") $smokeOut -Recurse -Force
    $pkgSmoke = Join-Path $OutDir "packaging\smoke"
    New-Item -ItemType Directory -Force -Path $pkgSmoke | Out-Null
    Copy-Item (Join-Path $smokeSrc "*") $pkgSmoke -Recurse -Force
}
$reg = Join-Path $RepoRoot "packaging\Register-Autostart.ps1"
if (Test-Path $reg) { Copy-Item $reg (Join-Path $OutDir "packaging\Register-Autostart.ps1") -Force }

# Offline pip wheels (may be empty .gitkeep — Dockerfile falls back to PyPI)
$wheelsSrc = Join-Path $RepoRoot "vendor\python-wheels"
$wheelsDst = Join-Path $OutDir "vendor\python-wheels"
New-Item -ItemType Directory -Force -Path $wheelsDst | Out-Null
if (Test-Path $wheelsSrc) {
    Copy-Item (Join-Path $wheelsSrc "*") $wheelsDst -Force -ErrorAction SilentlyContinue
}
if (-not (Get-ChildItem $wheelsDst -Force -ErrorAction SilentlyContinue)) {
    Set-Content (Join-Path $wheelsDst ".gitkeep") -Value "" -Encoding ascii
}

# Strip forbidden leftovers if any robocopy creep
foreach ($bad in @("data", "tests", "fixtures", "samples", "Обучение", ".cursor", "docs", "artifacts", ".github")) {
    $p = Join-Path $OutDir $bad
    if (Test-Path $p) { Remove-Item $p -Recurse -Force }
}
Get-ChildItem $OutDir -Recurse -Directory -Force -ErrorAction SilentlyContinue |
    Where-Object { $_.Name -in @("tests", "fixtures", "__pycache__", ".pytest_cache") } |
    ForEach-Object { Remove-Item $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }
Get-ChildItem $OutDir -Force -Filter ".git*" -ErrorAction SilentlyContinue | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

if (-not $SkipAllowlistCheck) {
    & (Join-Path $PSScriptRoot "test-payload.ps1") -StageDir $OutDir
}

Write-Host "Staged (slim): $OutDir"
(Get-ChildItem $OutDir -Recurse -File | Measure-Object).Count

# Скачивание образов + up с логом (скрытое окно). Exit 0 = OK.
param(
    [Parameter(Mandatory = $true)]
    [string]$AppPath,
    [string]$LogPath = "",
    [string]$ImageTag = "",
    [int]$PullRetries = 3,
    [switch]$PreferBuild
)
$ErrorActionPreference = "Continue"
if (-not $LogPath) {
    $LogPath = Join-Path $env:TEMP ("rag5060-stack-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".log")
}
New-Item -ItemType Directory -Force -Path (Split-Path $LogPath) | Out-Null
function Log([string]$m) {
    $line = "$(Get-Date -Format o) $m"
    Add-Content $LogPath $line -Encoding utf8
    Write-Output $line
}

if (-not (Test-Path (Join-Path $AppPath "docker-compose.yml"))) {
    Log "FAIL: нет docker-compose.yml в $AppPath"
    exit 1
}

$verFile = Join-Path $AppPath "VERSION"
if (-not $ImageTag -and (Test-Path $verFile)) {
    $ImageTag = (Get-Content $verFile -Raw).Trim()
}
if (-not $ImageTag) { $ImageTag = "0.3.0-dev" }
$env:RAG_IMAGE_TAG = $ImageTag

$files = @(
    "-f", "docker-compose.yml",
    "-f", "docker-compose.fastagg.yml",
    "-f", "docker-compose.bind.yml"
)
$imgOverlay = Join-Path $AppPath "docker-compose.images.yml"
if (Test-Path $imgOverlay) { $files += @("-f", "docker-compose.images.yml") }

# external overlays from .env
$envPath = Join-Path $AppPath ".env"
if (Test-Path $envPath) {
    $raw = Get-Content $envPath -Raw
    if ($raw -match "DATABASE_URL=.+@" -and $raw -notmatch "@postgres:") {
        if (Test-Path (Join-Path $AppPath "docker-compose.external-db.yml")) {
            $files += @("-f", "docker-compose.external-db.yml")
        }
    }
    if ($raw -match "QDRANT_URL=" -and $raw -notmatch "://qdrant") {
        if (Test-Path (Join-Path $AppPath "docker-compose.external-qdrant.yml")) {
            $files += @("-f", "docker-compose.external-qdrant.yml")
        }
    }
}

Push-Location $AppPath
try {
    $pulled = $false
    $apiImg = "ghcr.io/scykorr/rag-5060-api:$ImageTag"

    # Fast path: local tag already present (unpublished GHCR) — skip slow pull retries.
    if (-not $PreferBuild) {
        $localId = (& docker images -q $apiImg 2>$null | Select-Object -First 1)
        if ($localId) {
            Log "local image present $apiImg ($localId) — up -d without pull/build"
            $prev = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            & docker @(@("compose") + $files + @("up", "-d", "--remove-orphans")) 2>&1 | ForEach-Object { Log "$_" }
            $code = $LASTEXITCODE
            $ErrorActionPreference = $prev
            if ($code -eq 0) {
                Log "stack up OK (local image)"
                exit 0
            }
            Log "up with local image failed code=$code — continue pull/build"
        }
    }

    if (-not $PreferBuild -and (Test-Path $imgOverlay)) {
        for ($i = 1; $i -le $PullRetries; $i++) {
            Log "Этап: docker compose pull (попытка $i/$PullRetries), tag=$ImageTag"
            $prev = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            & docker @(@("compose") + $files + @("pull")) 2>&1 | ForEach-Object { Log "$_" }
            $code = $LASTEXITCODE
            $ErrorActionPreference = $prev
            if ($code -eq 0) { $pulled = $true; Log "pull OK"; break }
            # Unpublished tag: one short pause then fall through (do not burn ~45s).
            Log "pull failed code=$code"
            if ($i -lt $PullRetries) { Start-Sleep 3 }
        }
    }

    if ($pulled) {
        Log "Этап: docker compose up -d (без локальной сборки)"
        $prev = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        & docker @(@("compose") + $files + @("up", "-d", "--remove-orphans")) 2>&1 | ForEach-Object { Log "$_" }
        $code = $LASTEXITCODE
        $ErrorActionPreference = $prev
        if ($code -ne 0) {
            Log "up after pull failed — fallback на build"
            $pulled = $false
        }
    }

    # GHCR may deny unpublished tags; reuse a local image if present (no rebuild).
    if (-not $pulled) {
        $localId = (& docker images -q $apiImg 2>$null | Select-Object -First 1)
        if ($localId) {
            Log "local image present $apiImg ($localId) — up -d without build"
            $prev = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            & docker @(@("compose") + $files + @("up", "-d", "--remove-orphans")) 2>&1 | ForEach-Object { Log "$_" }
            $code = $LASTEXITCODE
            $ErrorActionPreference = $prev
            if ($code -eq 0) {
                Log "stack up OK (local image)"
                exit 0
            }
            Log "up with local image failed code=$code — fallback на build"
        }
    }

    if (-not $pulled) {
        Log "Этап: docker compose up -d --build (fallback / PreferBuild)"
        $prev = $ErrorActionPreference
        $ErrorActionPreference = "Continue"
        & docker @(@("compose") + $files + @("up", "-d", "--build", "--remove-orphans")) 2>&1 | ForEach-Object { Log "$_" }
        $code = $LASTEXITCODE
        $ErrorActionPreference = $prev
        if ($code -ne 0) {
            Log "FAIL compose up: $code"
            exit $code
        }
    }
    Log "stack up OK"
    exit 0
} finally {
    Pop-Location
}

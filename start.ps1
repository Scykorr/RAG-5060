#Requires -Version 5.1
<#
  Start RAG5060 on this laptop (Docker Desktop on Windows, data on D:).
  Picks a free UI port, never steals fastagg ports (11435/47080/18080-18082).
  Does not start a second stack if nginx is already healthy.
#>
param(
    [switch]$NoBrowser,
    [switch]$Rebuild,
    [int]$UiPort = 0
)

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
Set-Location $Root
. (Join-Path $Root 'scripts\win-ports.ps1')

$PortFile = Join-Path $Root '.rag-ui-port'

function Ensure-DataDirs {
    @(
        'D:\RAG5060\inbox',
        'D:\RAG5060\backups',
        'D:\RAG5060\volumes\pgdata',
        'D:\RAG5060\volumes\valkey',
        'D:\RAG5060\volumes\qdrant',
        'D:\RAG5060\volumes\ollama',
        'D:\RAG5060\volumes\ragdata',
        'D:\Caches\pip',
        'D:\Caches\huggingface'
    ) | ForEach-Object {
        New-Item -ItemType Directory -Force -Path $_ | Out-Null
    }
}

function Get-ComposeFiles {
    $files = @('-f', 'docker-compose.yml')
    if (Test-Path (Join-Path $Root 'docker-compose.override.yml')) {
        $files += @('-f', 'docker-compose.override.yml')
    }
    if (Test-Path (Join-Path $Root 'docker-compose.fastagg.yml')) {
        $files += @('-f', 'docker-compose.fastagg.yml')
    }
    return $files
}

function Get-NginxPublishedPort {
    $files = Get-ComposeFiles
    $raw = docker compose @files --profile core ps --format json nginx 2>$null
    if (-not $raw) { return $null }
    $nginx = $raw | ForEach-Object { $_ | ConvertFrom-Json -ErrorAction SilentlyContinue } |
        Where-Object { $_ -and $_.Service -eq 'nginx' } |
        Select-Object -First 1
    if (-not $nginx -or $nginx.State -ne 'running') { return $null }
    if ($nginx.Publishers) {
        $pub = @($nginx.Publishers) | Where-Object { $_.TargetPort -eq 8080 -and $_.PublishedPort } |
            Select-Object -First 1
        if ($pub) { return [int]$pub.PublishedPort }
    }
    if ([string]$nginx.Ports -match ':(\d+)->8080') { return [int]$Matches[1] }
    return $null
}

function Test-RagHealthy([int]$Port) {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/api/health" -UseBasicParsing -TimeoutSec 4
        return ($r.StatusCode -eq 200)
    } catch {
        return $false
    }
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    throw 'Docker not found in PATH. Start Docker Desktop first.'
}
try { docker info | Out-Null } catch { throw 'Docker Engine is not running. Start Docker Desktop.' }
if (-not (Test-Path (Join-Path $Root '.env'))) {
    throw '.env missing. Copy .env.example to .env and set passwords.'
}

Ensure-DataDirs

$bootstrap = Join-Path $Root 'scripts\models\bootstrap.py'
if (Test-Path $bootstrap) {
    Write-Host '=== model bootstrap (missing fastagg roles) ==='
    $py = Get-Command python -ErrorAction SilentlyContinue
    if (-not $py) {
        Write-Warning 'python not on PATH; skip model bootstrap (RAG stays lexical until models are registered).'
    } else {
        & python $bootstrap
        if ($LASTEXITCODE -ne 0) {
            Write-Warning 'bootstrap degraded: RAG will keep lexical search until the missing GGUF is registered.'
        }
    }
    Write-Host ''
}

Write-Host '=== port map (reserved + candidates) ==='
Show-PortMap -Extra @(28080, 28180, 28280)
Write-Host ''

$existing = Get-NginxPublishedPort
if ($existing -and -not $Rebuild -and -not (Test-PortReserved $existing) -and (Test-RagHealthy $existing)) {
    $env:RAG_UI_PORT = "$existing"
    Set-Content -Path $PortFile -Value $existing -Encoding ascii
    $url = "http://127.0.0.1:$existing"
    Write-Host "Already running (reuse): $url"
    Write-Host ''
    docker compose @(Get-ComposeFiles) --profile core ps
    Write-Host ''
    try {
        $h = Invoke-WebRequest -Uri "$url/api/health" -UseBasicParsing -TimeoutSec 5
        Write-Host "HEALTHY  $($h.Content)"
    } catch {
        Write-Warning "health read failed: $($_.Exception.Message)"
    }
    if (-not $NoBrowser) { Start-Process $url }
    exit 0
}

if ($existing -and (Test-PortReserved $existing)) {
    Write-Warning "nginx published on reserved port $existing - recreating on a free UI port"
}

if ($UiPort -gt 0) {
    if (-not (Test-PortFree $UiPort) -and -not ($existing -eq $UiPort)) {
        throw "Requested UI port $UiPort is busy or reserved."
    }
    $port = $UiPort
} else {
    $port = Get-FreeUiPort
}

$env:RAG_UI_PORT = "$port"
Set-Content -Path $PortFile -Value $port -Encoding ascii
Write-Host "UI port: $port"
Write-Host 'Starting compose profile core (+ fastagg overlay, no local ollama)...'

$composeArgs = @(Get-ComposeFiles) + @('--profile', 'core', 'up', '-d')
if ($Rebuild) { $composeArgs += '--build' }
if (-not (Test-Path (Join-Path $Root 'docker-compose.fastagg.yml'))) {
    Write-Warning 'docker-compose.fastagg.yml missing - falling back without overlay'
    $composeArgs = @('--profile', 'core', 'up', '-d')
    if ($Rebuild) { $composeArgs += '--build' }
}
docker compose @composeArgs
if ($LASTEXITCODE -ne 0) { throw "docker compose up failed (exit $LASTEXITCODE)" }

$url = "http://127.0.0.1:$port"
Write-Host 'Waiting for healthy...'
$ok = $false
for ($i = 0; $i -lt 60; $i++) {
    if (Test-RagHealthy $port) { $ok = $true; break }
    Write-Host ("  ... {0}/60" -f ($i + 1))
    Start-Sleep -Seconds 2
}

Write-Host ''
Write-Host '=== compose status ==='
docker compose @(Get-ComposeFiles) --profile core ps
Write-Host ''

if (-not $ok) {
    Write-Warning "Stack started but /api/health not ready yet."
    Write-Host "Open manually: $url"
} else {
    Write-Host "HEALTHY  $url"
    if (-not $NoBrowser) { Start-Process $url }
}

Write-Host ''
Write-Host "Login: ADMIN_LOGIN / ADMIN_PASSWORD in .env"
Write-Host "Inbox: D:\RAG5060\inbox"
Write-Host "Stop:  .\stop.bat   (add -AlsoFastagg to stop.ps1 to close coordinator)"

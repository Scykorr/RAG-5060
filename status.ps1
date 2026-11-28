#Requires -Version 5.1
$ErrorActionPreference = 'Continue'
$Root = $PSScriptRoot
Set-Location $Root
. (Join-Path $Root 'scripts\win-ports.ps1')

$PortFile = Join-Path $Root '.rag-ui-port'
$port = $null
if (Test-Path $PortFile) {
    $port = (Get-Content $PortFile -Raw).Trim()
    if ($port) { $env:RAG_UI_PORT = $port }
}

$files = @('-f', 'docker-compose.yml')
if (Test-Path (Join-Path $Root 'docker-compose.override.yml')) { $files += @('-f', 'docker-compose.override.yml') }
if (Test-Path (Join-Path $Root 'docker-compose.fastagg.yml')) { $files += @('-f', 'docker-compose.fastagg.yml') }

Write-Host '=== ports ==='
$extra = @()
if ($port) { $extra += [int]$port }
$extra += @(28080, 28180)
Show-PortMap -Extra $extra
Write-Host ''

Write-Host '=== compose ==='
docker compose @files --profile core --profile ollama ps
Write-Host ''

Write-Host '=== fastagg ==='
$faPids = Get-FastaggPids
if ($faPids -and $faPids.Count -gt 0) {
    Write-Host ("coordinator pids: {0}" -f ($faPids -join ', '))
} else {
    Write-Host 'coordinator pids: (none)'
}
try {
    $fh = Invoke-WebRequest -Uri 'http://127.0.0.1:11435/fastagg/health' -UseBasicParsing -TimeoutSec 5
    Write-Host $fh.Content
} catch {
    Write-Host "fastagg API down ($($_.Exception.Message))"
}
Write-Host ''

if ($port) {
    $url = "http://127.0.0.1:$port"
    Write-Host "UI port file: $port"
    if (Test-PortReserved ([int]$port)) {
        Write-Warning "UI port $port is in the reserved/fastagg set - run .\start.ps1 to rebind"
    }
    try {
        $h = Invoke-WebRequest -Uri "$url/api/health" -UseBasicParsing -TimeoutSec 5
        Write-Host "rag health: $($h.Content)"
        Write-Host "open:       $url"
    } catch {
        Write-Host "rag health: down ($($_.Exception.Message))"
    }
} else {
    Write-Host 'No .rag-ui-port - run .\start.ps1'
}

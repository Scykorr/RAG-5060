#Requires -Version 5.1
<#
  Stop RAG5060 compose stack. Volumes on D:\RAG5060 are kept.
  Does not touch fastagg unless -AlsoFastagg.
#>
param(
    [switch]$AlsoFastagg,
    [switch]$RemoveOrphans
)

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
Set-Location $Root
. (Join-Path $Root 'scripts\win-ports.ps1')

$PortFile = Join-Path $Root '.rag-ui-port'
if (Test-Path $PortFile) {
    $port = (Get-Content $PortFile -Raw).Trim()
    if ($port) { $env:RAG_UI_PORT = $port }
}

$files = @('-f', 'docker-compose.yml')
if (Test-Path (Join-Path $Root 'docker-compose.override.yml')) { $files += @('-f', 'docker-compose.override.yml') }
if (Test-Path (Join-Path $Root 'docker-compose.fastagg.yml')) { $files += @('-f', 'docker-compose.fastagg.yml') }

Write-Host 'Stopping RAG5060 (volumes kept)...'
$downArgs = $files + @('--profile', 'core', '--profile', 'ollama', 'down')
if ($RemoveOrphans) { $downArgs += '--remove-orphans' }
docker compose @downArgs
if ($LASTEXITCODE -ne 0) { throw "docker compose down failed (exit $LASTEXITCODE)" }

if (Test-Path $PortFile) {
    Remove-Item $PortFile -Force -ErrorAction SilentlyContinue
    Write-Host 'Cleared .rag-ui-port'
}

if ($AlsoFastagg) {
    Write-Host 'Stopping fastagg coordinator (+ its llama-server if from user-data)...'
    [void](Stop-FastaggCoordinators)
} else {
    Write-Host 'Stopped. (fastagg left running - use: .\stop.ps1 -AlsoFastagg)'
}

Write-Host ''
Write-Host '=== ports after stop ==='
Show-PortMap -Extra @(28080)

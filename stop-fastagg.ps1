#Requires -Version 5.1
# Stop fastagg coordinator and its llama-server (user-data runtime only).
$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
. (Join-Path $Root 'scripts\win-ports.ps1')

$n = Stop-FastaggCoordinators
Write-Host "Stopped $n coordinator process tree request(s)."
Write-Host ''
Write-Host '=== ports ==='
Show-PortMap

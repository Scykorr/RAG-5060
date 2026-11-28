#Requires -Version 5.1
<#
  Start a single fastagg coordinator (API :11435, dashboard :47080).
  Refuses to spawn duplicates; kills zombie coordinators only when -ForceRestart.
#>
param(
    [switch]$ForceRestart
)

$ErrorActionPreference = 'Stop'
$Root = $PSScriptRoot
. (Join-Path $Root 'scripts\win-ports.ps1')

$fa = 'D:\programms\fast_aggregation\fast_aggregation\.venv\Scripts\fastagg.exe'
$data = 'D:\programms\fast_aggregation\user-data'
$logDir = Join-Path $data 'logs'
if (-not (Test-Path $fa)) { throw "fastagg.exe not found: $fa" }
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
New-Item -ItemType Directory -Force -Path (Join-Path $data 'models') | Out-Null

function Test-FastaggHealth {
    try {
        $r = Invoke-WebRequest 'http://127.0.0.1:11435/fastagg/health' -UseBasicParsing -TimeoutSec 3
        return $r.Content
    } catch {
        return $null
    }
}

$existing = Test-FastaggHealth
$pids = Get-FastaggPids

if ($existing -and -not $ForceRestart) {
    if ($pids.Count -gt 1) {
        Write-Warning "Multiple fastagg coordinators ($($pids -join ',')). Re-run with -ForceRestart to collapse to one."
    }
    Write-Host "Already running (pids=$($pids -join ',')): $existing"
    exit 0
}

if ($ForceRestart -or ($pids.Count -gt 0 -and -not $existing)) {
    Write-Host 'Cleaning previous fastagg coordinator process(es)...'
    [void](Stop-FastaggCoordinators)
    Start-Sleep -Seconds 2
}

# Ensure API/dashboard ports are free before bind
foreach ($p in @(11435, 47080)) {
    $owners = Get-PortOwner $p
    if ($owners) {
        $names = ($owners | ForEach-Object { "$($_.ProcessName):$($_.Pid)" }) -join ', '
        # After cleanup, if still busy and not ours - abort
        if (-not (Test-FastaggHealth)) {
            throw "Port $p still busy ($names). Free it or stop the owner before starting fastagg."
        }
    }
}

$out = Join-Path $logDir 'coordinator-stdout.log'
$err = Join-Path $logDir 'coordinator-stderr.log'
Start-Process -FilePath $fa -ArgumentList @(
    'coordinator',
    '--data-dir', $data,
    '--api-bind', '127.0.0.1',
    '--api-port', '11435',
    '--port', '47080',
    '--models-dir', (Join-Path $data 'models')
) -WindowStyle Minimized -RedirectStandardOutput $out -RedirectStandardError $err

Write-Host 'Waiting for :11435 ...'
for ($i = 0; $i -lt 40; $i++) {
    $h = Test-FastaggHealth
    if ($h) {
        Write-Host 'OK dashboard https://127.0.0.1:47080'
        Write-Host 'OK API       http://127.0.0.1:11435'
        Write-Host "pids: $((Get-FastaggPids) -join ', ')"
        Write-Host $h
        exit 0
    }
    Start-Sleep -Seconds 1
}
Write-Host 'Failed. stderr:'
Get-Content $err -ErrorAction SilentlyContinue | Select-Object -Last 40
exit 1

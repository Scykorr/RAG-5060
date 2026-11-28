#Requires -Version 5.1
<#
  Shared port helpers for laptop RAG + fastagg coexistence (Docker Desktop / Windows).
  Dot-source from start/stop/status scripts.
#>

# Ports that must never be claimed by RAG UI nginx publish.
# 18080-18082: fastagg llama-server / optional embed+rerank roles on this laptop.
# 11435 / 47080: fastagg API + dashboard.
# 5432: host PostgreSQL often present; 8080: other httpd on this machine.
$script:RagReservedPorts = @(
    11435, 47080, 18080, 18081, 18082, 5432, 6333, 6379, 8080
)

# Prefer 28080 so we never fight fastagg engine on 18080.
$script:RagPreferredUiPorts = @(
    28080, 28180, 28280, 8081, 8888, 9080, 30080, 38080
)

function Get-TcpListeners([int]$Port) {
    @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
}

function Get-PortOwner([int]$Port) {
    $rows = Get-TcpListeners $Port
    if (-not $rows -or $rows.Count -eq 0) { return $null }
    $out = @()
    foreach ($r in $rows) {
        $proc = Get-Process -Id $r.OwningProcess -ErrorAction SilentlyContinue
        $out += [pscustomobject]@{
            Port        = $Port
            Pid         = $r.OwningProcess
            ProcessName = if ($proc) { $proc.ProcessName } else { '?' }
            Address     = $r.LocalAddress
        }
    }
    return $out
}

function Test-PortFree([int]$Port) {
    if ($script:RagReservedPorts -contains $Port) { return $false }
    $busy = Get-TcpListeners $Port
    if ($busy -and $busy.Count -gt 0) { return $false }
    try {
        $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $Port)
        $listener.Start()
        $listener.Stop()
        return $true
    } catch {
        return $false
    }
}

function Test-PortReserved([int]$Port) {
    return ($script:RagReservedPorts -contains $Port)
}

function Get-FreeUiPort {
    param([int[]]$Prefer = $script:RagPreferredUiPorts)
    foreach ($p in $Prefer) {
        if (Test-PortFree $p) { return [int]$p }
    }
    for ($i = 0; $i -lt 120; $i++) {
        $p = Get-Random -Minimum 28000 -Maximum 40000
        if (Test-PortFree $p) { return [int]$p }
    }
    throw 'No free TCP port found for RAG UI (avoided fastagg/reserved ranges).'
}

function Show-PortMap {
    param([int[]]$Extra = @())
    $ports = @($script:RagReservedPorts + $Extra) | Sort-Object -Unique
    foreach ($p in $ports) {
        $owners = Get-PortOwner $p
        if (-not $owners) {
            Write-Host ("  {0,-6} free" -f $p)
        } else {
            foreach ($o in $owners) {
                Write-Host ("  {0,-6} LISTEN pid={1} {2} ({3})" -f $p, $o.Pid, $o.ProcessName, $o.Address)
            }
        }
    }
}

function Get-FastaggPids {
    $pids = @()
    foreach ($proc in Get-CimInstance Win32_Process -ErrorAction SilentlyContinue) {
        $cl = [string]$proc.CommandLine
        if (-not $cl) { continue }
        if ($cl -match 'fastagg(\.exe)?.*coordinator' -or ($cl -match 'fastagg\.exe' -and $cl -match 'coordinator')) {
            $pids += [int]$proc.ProcessId
        }
    }
    return ($pids | Sort-Object -Unique)
}

function Stop-FastaggCoordinators {
    param([switch]$Quiet)
    $pids = Get-FastaggPids
    if (-not $pids -or $pids.Count -eq 0) {
        if (-not $Quiet) { Write-Host 'fastagg: no coordinator process' }
        return 0
    }
    foreach ($procId in $pids) {
        if (-not $Quiet) { Write-Host "fastagg: stopping pid $procId" }
        Stop-Process -Id $procId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 1
    # orphan llama-server left on 18080 after coordinator kill - leave it unless user asks;
    # only kill llama-server if it was started from fastagg user-data runtimes.
    $llama = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine -match 'llama-server' -and $_.CommandLine -match 'fast_aggregation\\user-data' }
    foreach ($p in $llama) {
        if (-not $Quiet) { Write-Host "fastagg: stopping llama-server pid $($p.ProcessId)" }
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
    return $pids.Count
}

# Проверка системы → JSON (для мастера / GUI).
param(
    [string]$DataDrive = "D",
    [long]$MinFreeGb = 30,
    [switch]$AsObject
)
$ErrorActionPreference = "Continue"

function Test-VirtEnabled {
    try {
        $f = Get-ComputerInfo -Property HyperVisorPresent, HyperVRequirementVirtualizationFirmwareEnabled -ErrorAction SilentlyContinue
        if ($f.HyperVisorPresent) { return @{ ok = $true; detail = "hypervisor present" } }
        if ($f.HyperVRequirementVirtualizationFirmwareEnabled) { return @{ ok = $true; detail = "firmware virt enabled" } }
    } catch {}
    try {
        $out = (systeminfo.exe 2>$null | Select-String -Pattern "Hyper-V|Виртуализац") -join "; "
        if ($out -match "Yes|Да") { return @{ ok = $true; detail = $out } }
        return @{ ok = $false; detail = $out }
    } catch {
        return @{ ok = $null; detail = "не удалось проверить" }
    }
}

$os = [System.Environment]::OSVersion.Version
$winOk = ($os.Major -ge 10)
$archOk = [Environment]::Is64BitOperatingSystem

$wsl = @{ ok = $false; detail = "не установлен" }
try {
    $wslList = & wsl.exe -l -v 2>&1 | Out-String
    if ($LASTEXITCODE -eq 0 -or $wslList -match "VERSION|Ubuntu|docker") {
        $wsl = @{ ok = $true; detail = ($wslList.Trim() -replace "\s+", " ").Substring(0, [Math]::Min(200, $wslList.Trim().Length)) }
    } else {
        $wsl = @{ ok = $false; detail = $wslList }
    }
} catch {
    $wsl = @{ ok = $false; detail = $_.Exception.Message }
}

$docker = @{ installed = $false; running = $false; detail = "" }
try {
    $dv = & docker version --format "{{.Server.Version}}" 2>&1
    if ($LASTEXITCODE -eq 0 -and "$dv" -match "\d") {
        $docker = @{ installed = $true; running = $true; detail = "engine $dv" }
    } else {
        $path = @(
            "${env:ProgramFiles}\Docker\Docker\Docker Desktop.exe",
            "${env:ProgramFiles(x86)}\Docker\Docker\Docker Desktop.exe"
        ) | Where-Object { Test-Path $_ } | Select-Object -First 1
        if ($path) {
            $docker = @{ installed = $true; running = $false; detail = "установлен, engine не отвечает: $dv" }
        } else {
            $docker = @{ installed = $false; running = $false; detail = "$dv" }
        }
    }
} catch {
    $docker = @{ installed = $false; running = $false; detail = $_.Exception.Message }
}

$free = $null
try {
    $d = Get-PSDrive -Name $DataDrive -ErrorAction SilentlyContinue
    if ($d) { $free = [math]::Round($d.Free / 1GB, 1) }
} catch {}
$diskOk = ($null -eq $free) -or ($free -ge $MinFreeGb)

$ramGb = $null
try {
    $ramGb = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB, 1)
} catch {}
$ramOk = ($null -eq $ramGb) -or ($ramGb -ge 8)

$net = @{ ok = $false; detail = "" }
try {
    $r = Invoke-WebRequest -Uri "https://github.com" -UseBasicParsing -TimeoutSec 8
    $net = @{ ok = ($r.StatusCode -ge 200); detail = "github.com HTTP $($r.StatusCode)" }
} catch {
    $net = @{ ok = $false; detail = $_.Exception.Message }
}

$virt = Test-VirtEnabled

$result = [ordered]@{
    checked_at = (Get-Date).ToString("o")
    windows = @{ ok = $winOk; detail = "$($os.Major).$($os.Minor) build $($os.Build)" }
    arch64 = @{ ok = $archOk; detail = if ($archOk) { "x64" } else { "не x64" } }
    virtualization = $virt
    wsl2 = $wsl
    docker = $docker
    disk = @{ ok = $diskOk; free_gb = $free; drive = $DataDrive; min_gb = $MinFreeGb }
    ram = @{ ok = $ramOk; gb = $ramGb }
    network = $net
    ready = [bool]($winOk -and $archOk -and $docker.running -and $diskOk)
}

if ($AsObject) { return $result }
$result | ConvertTo-Json -Depth 6

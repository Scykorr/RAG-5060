# Планировщик: раз в минуту — если есть pending-update.json, запустить update.ps1 скрыто.
param([string]$InstallRoot = "")
$ErrorActionPreference = "Continue"
if (-not $InstallRoot) {
    try { $InstallRoot = (Get-ItemProperty "HKLM:\Software\RAG5060").InstallDir } catch { $InstallRoot = "D:\RAG5060" }
}
$dataRoot = $InstallRoot
try {
    $dr = (Get-ItemProperty "HKLM:\Software\RAG5060").DataRoot
    if ($dr) { $dataRoot = $dr }
} catch {}
$pending = Join-Path $dataRoot "data\rag\host-control\pending-update.json"
if (-not (Test-Path $pending)) { exit 0 }
$lock = Join-Path $dataRoot "data\rag\host-control\update.lock"
if (Test-Path $lock) {
    $age = (Get-Date) - (Get-Item $lock).LastWriteTime
    if ($age.TotalMinutes -lt 90) { exit 0 }
}
New-Item -ItemType Directory -Force -Path (Split-Path $lock) | Out-Null
Set-Content $lock (Get-Date -Format o) -Encoding utf8
$logs = Join-Path $InstallRoot "logs"
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$log = Join-Path $logs "update-watch.log"
Add-Content $log "$(Get-Date -Format o) found pending-update" -Encoding utf8
try {
    $req = Get-Content $pending -Raw | ConvertFrom-Json
    Remove-Item $pending -Force -ErrorAction SilentlyContinue
    $update = Join-Path $InstallRoot "app\scripts\update.ps1"
    $args = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", $update, "-InstallRoot", $InstallRoot)
    if ($req.local_setup) { $args += @("-LocalSetup", [string]$req.local_setup) }
    Start-Process powershell.exe -ArgumentList $args -Wait -WindowStyle Hidden
    Add-Content $log "$(Get-Date -Format o) update finished" -Encoding utf8
} catch {
    Add-Content $log "$(Get-Date -Format o) ERROR $_" -Encoding utf8
} finally {
    Remove-Item $lock -Force -ErrorAction SilentlyContinue
}

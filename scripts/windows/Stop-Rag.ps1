param([string]$InstallRoot = "")
$ErrorActionPreference = "Continue"
$app = ""
try {
    $p = Get-ItemProperty "HKLM:\Software\RAG5060"
    if ($InstallRoot) { $root = $InstallRoot } else { $root = $p.InstallDir }
    $app = if ($p.AppPath) { $p.AppPath } else { Join-Path $root "app" }
} catch {
    $app = Join-Path ($(if ($InstallRoot) { $InstallRoot } else { "D:\RAG5060" })) "app"
}
$logDir = Join-Path (Split-Path $app) "logs"
if (-not (Test-Path $logDir)) { $logDir = Join-Path $app "..\logs" }
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir ("stop-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".log")
Push-Location $app
try {
    $out = & docker compose -f docker-compose.yml -f docker-compose.fastagg.yml -f docker-compose.bind.yml stop 2>&1 | Out-String
    Set-Content $log $out -Encoding utf8
} finally { Pop-Location }

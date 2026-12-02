# Автозапуск после входа: ждать Docker + fastagg, поднять стек, toast при сбое.
param([string]$InstallRoot = "")
$ErrorActionPreference = "Continue"
$open = Join-Path $PSScriptRoot "Open-Rag.ps1"
# Wait up to 5 min for Docker after login
$deadline = (Get-Date).AddMinutes(5)
while ((Get-Date) -lt $deadline) {
    try {
        $null = & docker info 2>&1
        if ($LASTEXITCODE -eq 0) { break }
    } catch {}
    $dd = "${env:ProgramFiles}\Docker\Docker\Docker Desktop.exe"
    if (Test-Path $dd) { Start-Process $dd -WindowStyle Hidden | Out-Null }
    Start-Sleep 8
}
# soft-wait fastagg
$faDeadline = (Get-Date).AddSeconds(60)
while ((Get-Date) -lt $faDeadline) {
    try {
        $r = Invoke-WebRequest "http://127.0.0.1:11435/fastagg/health" -UseBasicParsing -TimeoutSec 3
        if ($r.StatusCode -lt 300) { break }
    } catch {}
    Start-Sleep 3
}
& $open -InstallRoot $InstallRoot

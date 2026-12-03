# Regression for Install-Progress-Gui hang (null StandardOutput / UI EndOfStream).
# Does not start Docker. Exit 0 = PASS.
param(
    [string]$OutDir = ""
)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$gui = Join-Path $here "Install-Progress-Gui.ps1"
if (-not $OutDir) {
    $OutDir = Join-Path (Split-Path (Split-Path $here -Parent) -Parent) ("artifacts\" + (Get-Date -Format "yyyyMMdd-HHmmss") + "-gui-gfix")
}
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$log = Join-Path $OutDir "selftest.log"

$sw = [System.Diagnostics.Stopwatch]::StartNew()
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $gui -SelfTest *>&1 | Tee-Object -FilePath $log
$code = $LASTEXITCODE
$sw.Stop()

$report = @"
# Install-Progress-Gui G-fix SelfTest

- at: $(Get-Date -Format o)
- exit: $code
- elapsed_ms: $($sw.ElapsedMilliseconds)
- gui: $gui

## Expect

- mock `$null` StandardOutput does not hang
- exit 0 within a few seconds (Forms load may take ~10s)

## Result

$(if ($code -eq 0) { 'PASS' } else { 'FAIL' })

"@
Set-Content -Path (Join-Path $OutDir "REPORT.md") -Value $report -Encoding utf8
Write-Host "report: $OutDir\REPORT.md"
exit $code

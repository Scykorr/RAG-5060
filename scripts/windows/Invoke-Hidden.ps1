# Запуск PowerShell скрыто; stdout/stderr → лог. Возвращает exit code.
param(
    [Parameter(Mandatory = $true)]
    [string]$File,
    [string[]]$ArgumentList = @(),
    [string]$LogPath = "",
    [string]$WorkingDirectory = "",
    [int]$TimeoutSec = 0
)
$ErrorActionPreference = "Stop"
if (-not $LogPath) {
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $LogPath = Join-Path $env:TEMP "rag5060-$stamp.log"
}
$dir = Split-Path -Parent $LogPath
if ($dir) { New-Item -ItemType Directory -Force -Path $dir | Out-Null }
$arg = @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $File) + $ArgumentList
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$psi.Arguments = ($arg | ForEach-Object {
    if ($_ -match '\s') { '"' + ($_ -replace '"', '\"') + '"' } else { $_ }
}) -join " "
$psi.UseShellExecute = $false
$psi.CreateNoWindow = $true
$psi.RedirectStandardOutput = $true
$psi.RedirectStandardError = $true
if ($WorkingDirectory) { $psi.WorkingDirectory = $WorkingDirectory }
$p = [System.Diagnostics.Process]::Start($psi)
$stdout = $p.StandardOutput.ReadToEnd()
$stderr = $p.StandardError.ReadToEnd()
if ($TimeoutSec -gt 0) {
    if (-not $p.WaitForExit($TimeoutSec * 1000)) {
        try { $p.Kill() } catch {}
        throw "Timeout ${TimeoutSec}s: $File"
    }
} else {
    $p.WaitForExit()
}
@(
    "=== $(Get-Date -Format o) exit=$($p.ExitCode) ===",
    "CMD: $($psi.Arguments)",
    $stdout,
    $stderr
) | Add-Content -Path $LogPath -Encoding utf8
return $p.ExitCode

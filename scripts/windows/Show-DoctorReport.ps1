# Диагностика без консоли → HTML в logs\ и открыть в браузере.
param([string]$InstallRoot = "")
$ErrorActionPreference = "Continue"
$root = $InstallRoot
$app = ""
try {
    $p = Get-ItemProperty "HKLM:\Software\RAG5060"
    if (-not $root) { $root = $p.InstallDir }
    $app = if ($p.AppPath) { $p.AppPath } else { Join-Path $root "app" }
} catch {
    if (-not $root) { $root = "D:\RAG5060" }
    $app = Join-Path $root "app"
}
$logs = Join-Path $root "logs"
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$work = Join-Path $logs "doctor-$stamp"
New-Item -ItemType Directory -Force -Path $work | Out-Null

$doctor = Join-Path $app "scripts\doctor.ps1"
if (Test-Path $doctor) {
    Start-Process -FilePath "powershell.exe" -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
        "-File", $doctor, "-RagPath", $app, "-OutDir", $work
    ) -Wait -WindowStyle Hidden
}

$chk = & (Join-Path $PSScriptRoot "Test-Prerequisites.ps1") -AsObject
$health = $null
$port = 28080
try { $port = [int](Get-ItemProperty "HKLM:\Software\RAG5060").UiPort } catch {}
try { $health = Invoke-RestMethod "http://127.0.0.1:$port/api/health" -TimeoutSec 10 } catch {}

$html = @"
<!DOCTYPE html><html lang="ru"><head><meta charset="utf-8"><title>RAG5060 Диагностика</title>
<style>body{font-family:Segoe UI,sans-serif;margin:2rem;background:#0f1419;color:#e7ecf1}
pre{background:#1a2332;padding:1rem;overflow:auto;border-radius:8px}
.ok{color:#3dd68c}.bad{color:#ff6b6b}.warn{color:#ffd166}</style></head><body>
<h1>RAG5060 — диагностика $stamp</h1>
<p>Корень: <code>$root</code></p>
<h2>Система</h2>
<pre>$([System.Net.WebUtility]::HtmlEncode(($chk | ConvertTo-Json -Depth 6)))</pre>
<h2>Health</h2>
<pre>$([System.Net.WebUtility]::HtmlEncode(($(if($health){$health|ConvertTo-Json -Depth 6}else{'нет ответа'}))))</pre>
<p>Подробности doctor: <code>$work</code></p>
</body></html>
"@
$outHtml = Join-Path $logs "doctor-$stamp.html"
Set-Content -Path $outHtml -Value $html -Encoding utf8
Start-Process $outHtml

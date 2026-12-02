# Один клик: поднять стек при необходимости → health → открыть UI. Без консоли.
param(
    [string]$InstallRoot = "",
    [int]$TimeoutSec = 180,
    [switch]$NoBrowser
)
$ErrorActionPreference = "Stop"
$ErrorActionPreference = "Continue"

function Get-InstallInfo {
    $info = @{ InstallRoot = "D:\RAG5060"; AppPath = ""; UiPort = 28080 }
    try {
        $p = Get-ItemProperty -Path "HKLM:\Software\RAG5060" -ErrorAction Stop
        if ($p.InstallDir) { $info.InstallRoot = $p.InstallDir }
        if ($p.AppPath) { $info.AppPath = $p.AppPath }
        if ($p.UiPort) { $info.UiPort = [int]$p.UiPort }
    } catch {}
    if ($InstallRoot) { $info.InstallRoot = $InstallRoot }
    if (-not $info.AppPath) { $info.AppPath = Join-Path $info.InstallRoot "app" }
    return $info
}

$info = Get-InstallInfo
$app = $info.AppPath
$logDir = Join-Path $info.InstallRoot "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir ("open-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".log")

function Log($m) { Add-Content $log "$(Get-Date -Format o) $m" -Encoding utf8 }

Log "Open-Rag app=$app"

# Ensure Docker running
try {
    $null = & docker info 2>&1
    if ($LASTEXITCODE -ne 0) {
        $dd = "${env:ProgramFiles}\Docker\Docker\Docker Desktop.exe"
        if (Test-Path $dd) { Start-Process $dd -WindowStyle Hidden; Log "started Docker Desktop" }
        $deadline = (Get-Date).AddMinutes(3)
        while ((Get-Date) -lt $deadline) {
            $null = & docker info 2>&1
            if ($LASTEXITCODE -eq 0) { break }
            Start-Sleep 5
        }
    }
} catch { Log "docker: $_" }

$start = Join-Path $app "scripts\start.ps1"
if (Test-Path $start) {
    Log "start.ps1"
    $p = Start-Process -FilePath "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" `
        -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden", "-File", $start, "-RagPath", $app) `
        -Wait -PassThru -WindowStyle Hidden
    Log "start exit=$($p.ExitCode)"
}

$port = $info.UiPort
$ui = "http://127.0.0.1:$port"
$ok = $false
$deadline = (Get-Date).AddSeconds($TimeoutSec)
while ((Get-Date) -lt $deadline) {
    try {
        $h = Invoke-RestMethod -Uri "$ui/api/health" -TimeoutSec 5
        if ($h.ready -or $h.status) { $ok = $true; Log "health ok version=$($h.version)"; break }
    } catch { Start-Sleep 2 }
}
if (-not $NoBrowser) {
    try { Start-Process $ui } catch { Log "browser: $_" }
}
if (-not $ok) {
    # Toast notification (no console)
    try {
        [Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
        $xml = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
        $text = $xml.GetElementsByTagName("text")
        $text.Item(0).AppendChild($xml.CreateTextNode("RAG5060")) | Out-Null
        $text.Item(1).AppendChild($xml.CreateTextNode("Стек не ответил на $ui. См. $log")) | Out-Null
        $toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
        [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("RAG5060").Show($toast)
    } catch {
        # fallback balloon via WinForms NotifyIcon
        try {
            Add-Type -AssemblyName System.Windows.Forms
            $n = New-Object System.Windows.Forms.NotifyIcon
            $n.Icon = [System.Drawing.SystemIcons]::Warning
            $n.Visible = $true
            $n.ShowBalloonTip(8000, "RAG5060", "Стек не ответил. Лог: $log", [System.Windows.Forms.ToolTipIcon]::Warning)
            Start-Sleep 3
            $n.Dispose()
        } catch { Log "notify fail: $_" }
    }
    exit 1
}
exit 0

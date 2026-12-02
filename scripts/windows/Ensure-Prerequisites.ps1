# Установка/запуск WSL2 и Docker Desktop. Лог в -LogPath. Resume после reboot через RunOnce.
param(
    [ValidateSet("Check", "InstallWsl", "InstallDocker", "StartDocker", "All")]
    [string]$Action = "All",
    [string]$LogPath = "",
    [string]$ResumeScript = "",
    [switch]$Quiet
)
$ErrorActionPreference = "Stop"
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
if (-not $LogPath) {
    $base = "D:\RAG5060"
    if (Test-Path "HKLM:\Software\RAG5060") {
        try { $base = (Get-ItemProperty "HKLM:\Software\RAG5060").InstallDir } catch {}
    }
    $LogPath = Join-Path $base "logs\prereq-$stamp.log"
}
New-Item -ItemType Directory -Force -Path (Split-Path $LogPath) | Out-Null

function Log([string]$Msg) {
    $line = "$(Get-Date -Format o) $Msg"
    Add-Content -Path $LogPath -Value $line -Encoding utf8
    if (-not $Quiet) { Write-Host $line }
}

function Set-RunOnceResume {
    param([string]$ScriptPath)
    if (-not $ScriptPath -or -not (Test-Path $ScriptPath)) { return }
    $cmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$ScriptPath`" -Action All -Quiet"
    New-ItemProperty -Path "HKLM:\Software\Microsoft\Windows\CurrentVersion\RunOnce" -Name "RAG5060PrereqResume" -Value $cmd -PropertyType String -Force | Out-Null
    Log "RunOnce зарегистрирован для продолжения после перезагрузки"
}

Log "Ensure-Prerequisites Action=$Action"

if ($Action -in @("InstallWsl", "All")) {
    $chk = & (Join-Path $PSScriptRoot "Test-Prerequisites.ps1") -AsObject
    if (-not $chk.wsl2.ok) {
        Log "Установка WSL2 (wsl --install --no-distribution)…"
        try {
            $out = & wsl.exe --install --no-distribution 2>&1 | Out-String
            Log $out
            if ($out -match "перезагруз|restart|reboot|Reboot") {
                if ($ResumeScript) { Set-RunOnceResume -ScriptPath $ResumeScript }
                elseif ($PSCommandPath) { Set-RunOnceResume -ScriptPath $PSCommandPath }
                Log "ТРЕБУЕТСЯ ПЕРЕЗАГРУЗКА после WSL"
                exit 3010  # reboot required convention
            }
        } catch {
            Log "WSL install error: $($_.Exception.Message)"
            if ($Action -eq "InstallWsl") { exit 1 }
        }
    } else {
        Log "WSL уже ок: $($chk.wsl2.detail)"
    }
}

if ($Action -in @("InstallDocker", "All")) {
    $chk = & (Join-Path $PSScriptRoot "Test-Prerequisites.ps1") -AsObject
    if (-not $chk.docker.installed) {
        $tmp = Join-Path $env:TEMP "DockerDesktopInstaller.exe"
        $url = "https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe"
        Log "Скачивание Docker Desktop: $url"
        try {
            Invoke-WebRequest -Uri $url -OutFile $tmp -UseBasicParsing
            Log "Тихая установка Docker Desktop…"
            $p = Start-Process -FilePath $tmp -ArgumentList @("install", "--quiet", "--accept-license") -Wait -PassThru -WindowStyle Hidden
            Log "Docker installer exit=$($p.ExitCode)"
            if ($p.ExitCode -notin @(0, 3010)) { throw "Docker installer failed: $($p.ExitCode)" }
            if ($p.ExitCode -eq 3010) {
                if ($ResumeScript) { Set-RunOnceResume -ScriptPath $ResumeScript }
                Log "ТРЕБУЕТСЯ ПЕРЕЗАГРУЗКА после Docker"
                exit 3010
            }
        } catch {
            Log "Docker install error: $($_.Exception.Message)"
            if ($Action -eq "InstallDocker") { exit 1 }
        }
    } else {
        Log "Docker установлен: $($chk.docker.detail)"
    }
}

if ($Action -in @("StartDocker", "All", "InstallDocker")) {
    $deadline = (Get-Date).AddMinutes(3)
    $dd = @(
        "${env:ProgramFiles}\Docker\Docker\Docker Desktop.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($dd) {
        Log "Запуск Docker Desktop…"
        Start-Process -FilePath $dd -WindowStyle Hidden | Out-Null
    }
    while ((Get-Date) -lt $deadline) {
        try {
            $v = & docker version --format "{{.Server.Version}}" 2>&1
            if ($LASTEXITCODE -eq 0 -and "$v" -match "\d") {
                Log "Docker engine готов: $v"
                exit 0
            }
        } catch {}
        Start-Sleep -Seconds 5
        Log "ожидание Docker engine…"
    }
    Log "Docker engine не ответил за 3 минуты"
    exit 2
}

exit 0

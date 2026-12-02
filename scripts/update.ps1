# Проверить GitHub Releases / локальный Setup.exe и запустить апгрейд (без -v).
param(
    [string]$InstallRoot = "",
    [string]$LocalSetup = "",
    [string]$Repo = "Scykorr/RAG-5060",
    [switch]$Offline
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "_rag5060-common.ps1")

if (-not $InstallRoot) {
    try {
        $InstallRoot = (Get-ItemProperty -Path "HKLM:\Software\RAG5060" -ErrorAction Stop).InstallDir
    } catch {
        $InstallRoot = "D:\RAG5060"
    }
}
$app = Join-Path $InstallRoot "app"
if (-not (Test-Path (Join-Path $app "docker-compose.yml"))) {
    throw "Не найден установленный app в $app"
}

$setup = $LocalSetup
if (-not $setup -and -not $Offline) {
    Write-Host "Запрос последнего релиза $Repo…"
    try {
        $rel = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest" -Headers @{ "User-Agent" = "RAG5060-update" }
        $asset = $rel.assets | Where-Object { $_.name -like "RAG5060-Setup-*.exe" } | Select-Object -First 1
        if (-not $asset) { throw "В релизе нет RAG5060-Setup-*.exe" }
        $tmp = Join-Path $env:TEMP $asset.name
        Write-Host "Скачиваю $($asset.browser_download_url)"
        Invoke-WebRequest -Uri $asset.browser_download_url -OutFile $tmp -UseBasicParsing
        $sumsAsset = $rel.assets | Where-Object { $_.name -eq "SHA256SUMS.txt" } | Select-Object -First 1
        if ($sumsAsset) {
            $sumFile = Join-Path $env:TEMP "SHA256SUMS.txt"
            Invoke-WebRequest -Uri $sumsAsset.browser_download_url -OutFile $sumFile -UseBasicParsing
            $line = Get-Content $sumFile | Where-Object { $_ -match [regex]::Escape($asset.name) } | Select-Object -First 1
            if ($line) {
                $expect = ($line -split "\s+")[0].ToLower()
                $got = (Get-FileHash -Algorithm SHA256 $tmp).Hash.ToLower()
                if ($expect -ne $got) { throw "SHA256 mismatch: expect $expect got $got" }
                Write-Host "SHA256 OK"
            }
        }
        $setup = $tmp
    } catch {
        Write-Host "Онлайн-обновление недоступно: $($_.Exception.Message)" -ForegroundColor Yellow
        Write-Host "Укажите -LocalSetup path\to\RAG5060-Setup-*.exe или -Offline с локальным файлом."
        throw
    }
}

if (-not $setup -or -not (Test-Path $setup)) {
    throw "Нет файла установщика. Передайте -LocalSetup."
}

Write-Host "Бэкап перед апгрейдом (без docker compose -v)…"
try {
    $mode = Resolve-ComposeMode
    Backup-ExistingRagInstall -RagRoot $app -ModeInfo $mode | Out-Host
} catch {
    Write-Host "WARN backup: $($_.Exception.Message)" -ForegroundColor Yellow
}

Write-Host "Запуск Setup (апгрейд поверх AppId)…"
Start-Process -FilePath $setup -ArgumentList "/SILENT", "/SUPPRESSMSGBOXES", "/DIR=$InstallRoot" -Wait
Write-Host "Готово. Проверьте doctor / UI."

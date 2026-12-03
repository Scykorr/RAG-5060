# L1h: удаляет app-ссылки/ярлыки. data\ и inbox\ — только с -RemoveData и подтверждением.
param(
    [string]$InstallRoot = "D:\RAG5060",
    [switch]$RemoveData,
    [switch]$Yes
)

$ErrorActionPreference = "Stop"
$root = $InstallRoot.TrimEnd("\", "/")
$app = Join-Path $root "app"

Write-Host "Stop compose (если есть)…"
if (Test-Path (Join-Path $app "docker-compose.yml")) {
    Push-Location $app
    try {
        docker compose -f docker-compose.yml -f docker-compose.fastagg.yml -f docker-compose.bind.yml down 2>&1 | Out-Host
    } catch {}
    finally { Pop-Location }
}

$desk = [Environment]::GetFolderPath("Desktop")
Get-ChildItem $desk -Filter "RAG5060*.lnk" -ErrorAction SilentlyContinue | Remove-Item -Force

if ($RemoveData) {
    if (-not $Yes) {
        $ans = Read-Host "УДАЛИТЬ data/ и inbox/ в $root ? (backups\ сохраняются) Введите DELETE для подтверждения"
        if ($ans -ne "DELETE") {
            Write-Host "Отменено. data сохранены."
            exit 0
        }
    }
    # Never wipe backups\ on uninstall — operator keeps pg dumps / rag.env copies.
    foreach ($d in @("data", "inbox", "logs", "config", "offline", "models")) {
        $p = Join-Path $root $d
        if (Test-Path $p) {
            Write-Host "Removing $p"
            Remove-Item $p -Recurse -Force
        }
    }
    $bak = Join-Path $root "backups"
    if (Test-Path $bak) {
        Write-Host "backups\ сохранены: $bak"
    }
} else {
    Write-Host "data\, inbox\, backups\, config\ сохранены (без -RemoveData)."
}

if (Test-Path $app) {
    Write-Host "Removing app\ $app"
    Remove-Item $app -Recurse -Force
}

Write-Host "Uninstall done."

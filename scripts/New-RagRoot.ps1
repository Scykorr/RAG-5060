# L1h: создать раскладку корневой папки RAG5060 (без хардкода D:\).
param(
    [Parameter(Mandatory = $true)]
    [string]$InstallRoot,
    [string]$AppSource = "",
    [switch]$LinkModelsFromFastagg,
    [string]$FastaggUserData = ""
)

$ErrorActionPreference = "Stop"
$root = $InstallRoot.TrimEnd("\", "/")
$dirs = @(
    "app",
    "data\postgres",
    "data\qdrant",
    "data\valkey",
    "data\rag",
    "inbox\processed",
    "inbox\failed",
    "models",
    "backups",
    "logs",
    "config",
    "offline"
)
foreach ($d in $dirs) {
    $p = Join-Path $root $d
    New-Item -ItemType Directory -Force -Path $p | Out-Null
}

if ($AppSource -and (Test-Path (Join-Path $AppSource "docker-compose.yml"))) {
    $dest = Join-Path $root "app"
    if (-not (Test-Path (Join-Path $dest "docker-compose.yml"))) {
        Write-Host "Копирую app из $AppSource → $dest (без .git/vendor тяжёлых колёс опционально)…"
        robocopy $AppSource $dest /E /XD .git artifacts vendor\python-wheels .venv node_modules /NFL /NDL /NJH /NJS /nc /ns /np | Out-Null
    }
}

if ($LinkModelsFromFastagg) {
    $models = if ($FastaggUserData) { Join-Path $FastaggUserData "models" } else { "D:\programms\fast_aggregation\user-data\models" }
    $link = Join-Path $root "models"
    if ((Test-Path $models) -and -not (Test-Path (Join-Path $link ".linked"))) {
        Write-Host "Модели: junction $link → $models"
        if (Test-Path $link) { Remove-Item $link -Recurse -Force }
        cmd /c mklink /J `"$link`" `"$models`" | Out-Null
        Set-Content -Path (Join-Path $link ".linked") -Value $models
    }
}

Write-Host "Раскладка готова: $root"
Get-ChildItem $root | Select-Object Name, Mode

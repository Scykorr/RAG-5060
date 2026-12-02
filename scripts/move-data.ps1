# L1h: перенос data/ на новый путь (stop → copy → verify → switch config). Старое не удаляем.
param(
    [Parameter(Mandatory = $true)]
    [string]$To,
    [string]$From = "",
    [string]$RagPath = ""
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "_rag5060-common.ps1")

$app = if ($RagPath) { Get-RagRoot -Hint $RagPath } else { Get-RagRoot }
$envFile = Join-Path $app ".env"
$envMap = Read-DotEnv $envFile
$fromRoot = if ($From) { $From } elseif ($envMap["RAG_DATA_ROOT"]) { $envMap["RAG_DATA_ROOT"] -replace "/", "\" } else {
    throw "Не задан -From и нет RAG_DATA_ROOT в .env"
}
$toRoot = $To.TrimEnd("\", "/")

Write-Host "Stop compose…"
Push-Location $app
try {
    docker compose -f docker-compose.yml -f docker-compose.fastagg.yml -f docker-compose.bind.yml stop 2>&1 | Out-Host
} finally { Pop-Location }

Write-Host "Копирую $fromRoot → $toRoot (robocopy)…"
New-Item -ItemType Directory -Force -Path $toRoot | Out-Null
foreach ($sub in @("data", "inbox", "backups", "logs", "config", "models", "offline")) {
    $s = Join-Path $fromRoot $sub
    $d = Join-Path $toRoot $sub
    if (Test-Path $s) {
        New-Item -ItemType Directory -Force -Path $d | Out-Null
        robocopy $s $d /E /COPY:DAT /R:2 /W:2 /NFL /NDL /NJH /NJS | Out-Null
        if ($LASTEXITCODE -ge 8) { throw "robocopy failed for $sub code=$LASTEXITCODE" }
    }
}

# verify markers
$need = @(
    (Join-Path $toRoot "data\postgres"),
    (Join-Path $toRoot "config\rag.env")
)
foreach ($n in $need) {
    if (-not (Test-Path $n)) { Write-Host "WARN missing $n" -ForegroundColor Yellow }
}

$newData = ($toRoot -replace "\\", "/")
$inbox = ((Join-Path $toRoot "inbox") -replace "\\", "/")
$ragEnv = Join-Path $toRoot "config\rag.env"
if (Test-Path $ragEnv) {
    $txt = Get-Content $ragEnv -Raw
    $txt = $txt -replace "(?m)^RAG_DATA_ROOT=.*$", "RAG_DATA_ROOT=$newData"
    $txt = $txt -replace "(?m)^IMPORT_INBOX_HOST=.*$", "IMPORT_INBOX_HOST=$inbox"
    $txt = $txt -replace "(?m)^IMPORT_INBOX_HOST_HINT=.*$", "IMPORT_INBOX_HOST_HINT=$inbox"
    Set-Content $ragEnv $txt -Encoding UTF8
    Copy-Item $ragEnv $envFile -Force
}

Write-Host "Конфиг переключён на $toRoot. Старые данные в $fromRoot сохранены."
Write-Host "Запустите start.ps1 для подъёма стека."

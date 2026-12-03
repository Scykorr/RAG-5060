# L1h master installer: choose root → layout → rag.env → compose up → smoke.
# Wrapper: RAG5060-Setup.cmd
param(
    [string]$InstallRoot = "D:\RAG5060",
    [string]$AppSource = "",
    [string]$FastaggUrl = "",
    [string]$DatabaseUrl = "",
    [string]$QdrantUrl = "",
    [int]$UiPort = 28080,
    [string]$ComposeProjectName = "",
    [switch]$Wizard,
    [switch]$SkipSmoke,
    [switch]$LinkModelsFromFastagg
)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "_rag5060-common.ps1")

if ($Wizard) {
    Write-Host "=== RAG5060 Setup (мастер) ===" -ForegroundColor Cyan
    $ir = Read-Host "Путь установки [$InstallRoot]"
    if ($ir) { $InstallRoot = $ir }
    $fa = Read-Host "URL fastagg (пусто = автопоиск localhost / host.docker.internal / LAN)"
    if ($fa) { $FastaggUrl = $fa }
    $mode = Read-Host "БД: 1=встроенная (по умолчанию), 2=внешняя DATABASE_URL"
    if ($mode -eq "2") {
        $DatabaseUrl = Read-Host "DATABASE_URL (postgresql+psycopg://...)"
    }
    $qm = Read-Host "Qdrant: 1=встроенный, 2=внешний QDRANT_URL"
    if ($qm -eq "2") {
        $QdrantUrl = Read-Host "QDRANT_URL (http://host:6333)"
    }
    $up = Read-Host "Порт UI [$UiPort]"
    if ($up) { $UiPort = [int]$up }
}

# Preflight
if (-not (Test-DockerComposeAvailable)) {
    Write-Host @"
Docker Compose не найден.
Нужны: Windows 10/11, WSL2 + Docker Desktop (или Engine в WSL).
Установите Docker Desktop вручную, затем повторите. Тихая установка Docker этим скриптом не выполняется.
"@ -ForegroundColor Yellow
    throw "docker compose unavailable"
}

$cFree = Get-FreeGb "C"
if ($null -ne $cFree -and $cFree -lt 50) {
    Write-Host "ПРЕДУПРЕЖДЕНИЕ: на C: свободно ${cFree} ГБ (<50). Тяжёлые данные держите на D:." -ForegroundColor Yellow
}

$src = if ($AppSource) { $AppSource } else { Split-Path -Parent $PSScriptRoot }
& (Join-Path $PSScriptRoot "New-RagRoot.ps1") -InstallRoot $InstallRoot -AppSource $src -LinkModelsFromFastagg:$LinkModelsFromFastagg

$app = Join-Path $InstallRoot "app"
if (-not (Test-Path (Join-Path $app "docker-compose.yml"))) {
    throw "В $app нет docker-compose.yml — укажите -AppSource с клоном репозитория."
}

# Secrets
function New-Secret([int]$Len = 32) {
    $bytes = New-Object byte[] $Len
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    return ([Convert]::ToBase64String($bytes) -replace "[^a-zA-Z0-9]", "x").Substring(0, [Math]::Min(40, $Len))
}

$configDir = Join-Path $InstallRoot "config"
$ragEnv = Join-Path $configDir "rag.env"
$faHit = Find-FastaggUrl -Explicit $FastaggUrl
$faUrl = if ($faHit) { $faHit.Url } else { "http://host.docker.internal:11435" }

$pgPass = New-Secret 24
# Clean install default (zero-touch): admin/admin. Internal secrets stay RNG.
$adminPass = "admin"
$session = New-Secret 40
$proj = if ($ComposeProjectName) { $ComposeProjectName } else { "rag5060" }

$inboxHost = (Join-Path $InstallRoot "inbox") -replace "\\", "/"
$dataRoot = ($InstallRoot -replace "\\", "/")

$lines = @(
    "COMPOSE_PROJECT_NAME=$proj",
    "RAG_DATA_ROOT=$dataRoot",
    "RAG_UI_PORT=$UiPort",
    "IMPORT_INBOX_HOST=$inboxHost",
    "IMPORT_INBOX_HOST_HINT=$inboxHost",
    "IMPORT_INBOX=/var/lib/rag/inbox",
    "INBOX_WATCH=1",
    "POSTGRES_USER=rag",
    "POSTGRES_PASSWORD=$pgPass",
    "POSTGRES_DB=rag",
    "ADMIN_LOGIN=admin",
    "ADMIN_PASSWORD=$adminPass",
    "SESSION_SECRET=$session",
    "FASTAGG_URL=$faUrl",
    "OLLAMA_NO_CLOUD=1"
)

$composeExtra = @()
if ($DatabaseUrl) {
    $lines += "DATABASE_URL=$DatabaseUrl"
    $composeExtra += @("-f", "docker-compose.external-db.yml")
    Write-Host "Режим внешней БД — контейнер postgres не стартует."
} else {
    $lines += "DATABASE_URL=postgresql+psycopg://rag:${pgPass}@postgres:5432/rag"
}
if ($QdrantUrl) {
    $lines += "QDRANT_URL=$QdrantUrl"
    $composeExtra += @("-f", "docker-compose.external-qdrant.yml")
    Write-Host "Режим внешнего Qdrant — контейнер qdrant не стартует."
} else {
    $lines += "QDRANT_URL=http://qdrant:6333"
}

$lines += "RAG_COMPOSE_BIND=1"
Set-Content -Path $ragEnv -Value ($lines -join "`n") -Encoding UTF8
Copy-Item $ragEnv (Join-Path $app ".env") -Force
Write-Host "Конфиг: $ragEnv (секреты только здесь)" -ForegroundColor Green

# Offline images?
$offline = Join-Path $InstallRoot "offline"
if (Test-Path $offline) {
    Get-ChildItem $offline -Filter "*.tar" -ErrorAction SilentlyContinue | ForEach-Object {
        Write-Host "docker load $($_.Name)"
        docker load -i $_.FullName | Out-Host
    }
}

$env:COMPOSE_PROJECT_NAME = $proj
Push-Location $app
try {
    $argv = @("compose", "-f", "docker-compose.yml", "-f", "docker-compose.fastagg.yml", "-f", "docker-compose.bind.yml") + $composeExtra + @("up", "-d", "--build")
    Write-Host ("docker " + ($argv -join " "))
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & docker @argv 2>&1 | ForEach-Object { Write-Host $_ }
    $code = $LASTEXITCODE
    $ErrorActionPreference = $prev
    if ($code -ne 0) { throw "compose up failed: $code" }
} finally { Pop-Location }

$ui = "http://127.0.0.1:$UiPort"
$ok = Wait-HttpOk -Url "$ui/api/health" -TimeoutSec 180
if (-not $ok) { throw "API не стал healthy: $ui/api/health" }

if (-not $SkipSmoke) {
    Write-Host "Smoke login…"
    try {
        $sess = New-Object Microsoft.PowerShell.Commands.WebRequestSession
        Invoke-RestMethod -Uri "$ui/api/auth/login" -Method POST -ContentType "application/json" `
            -Body (@{ login = "admin"; password = $adminPass } | ConvertTo-Json) -WebSession $sess | Out-Null
        Write-Host "Smoke OK" -ForegroundColor Green
    } catch {
        Write-Host "Smoke login FAIL: $($_.Exception.Message)" -ForegroundColor Yellow
    }
}

# Shortcuts
$desk = [Environment]::GetFolderPath("Desktop")
$ws = New-Object -ComObject WScript.Shell
function New-Shortcut($Name, $Target, $Args) {
    $sc = $ws.CreateShortcut((Join-Path $desk $Name))
    $sc.TargetPath = $Target
    $sc.Arguments = $Args
    $sc.WorkingDirectory = $InstallRoot
    $sc.Save()
}
$ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
New-Shortcut "RAG5060 — запуск.lnk" $ps "-NoProfile -ExecutionPolicy Bypass -File `"$app\scripts\start.ps1`" -RagPath `"$app`""
New-Shortcut "RAG5060 — стоп.lnk" $ps "-NoProfile -ExecutionPolicy Bypass -Command `"Set-Location '$app'; docker compose -f docker-compose.yml -f docker-compose.fastagg.yml -f docker-compose.bind.yml stop`""
New-Shortcut "RAG5060 — inbox.lnk" "explorer.exe" $inboxHost.Replace("/", "\")
New-Shortcut "RAG5060 — doctor.lnk" $ps "-NoProfile -ExecutionPolicy Bypass -File `"$app\scripts\doctor.ps1`" -RagPath `"$app`""

Write-Host ""
Write-Host "Готово. UI: $ui  login=admin  password=$adminPass" -ForegroundColor Cyan
Write-Host "Inbox: $inboxHost"
Write-Host "Если fastagg не найден — degraded: поиск/extractive без генерации (Ollama не поднимали)."
try { Start-Process $ui } catch {}

# Called by Inno [Run] after files are laid out under InstallRoot.
param(
    [Parameter(Mandatory = $true)]
    [string]$InstallRoot,
    [string]$DataRoot = "",
    [string]$InboxPath = "",
    [string]$FastaggUrl = "",
    [string]$DatabaseUrl = "",
    [string]$QdrantUrl = "",
    [int]$UiPort = 28080,
    [string]$ComposeProjectName = "rag5060",
    [switch]$SkipSmoke,
    [switch]$OpenFirewallLan
)

$ErrorActionPreference = "Stop"
$InstallRoot = $InstallRoot.TrimEnd("\", "/")
if (-not $DataRoot) { $DataRoot = $InstallRoot }
if (-not $InboxPath) { $InboxPath = Join-Path $DataRoot "inbox" }

$app = Join-Path $InstallRoot "app"
$scripts = Join-Path $app "scripts"
if (-not (Test-Path (Join-Path $app "docker-compose.yml"))) {
    throw "Не найден docker-compose.yml в $app"
}

# Layout under DataRoot
foreach ($d in @(
        "data\postgres", "data\qdrant", "data\valkey", "data\rag",
        "inbox\processed", "inbox\failed", "models", "backups", "logs", "offline", "config"
    )) {
    New-Item -ItemType Directory -Force -Path (Join-Path $DataRoot $d) | Out-Null
}
if ($InboxPath -and ($InboxPath -ne (Join-Path $DataRoot "inbox"))) {
    New-Item -ItemType Directory -Force -Path (Join-Path $InboxPath "processed") | Out-Null
    New-Item -ItemType Directory -Force -Path (Join-Path $InboxPath "failed") | Out-Null
}

. (Join-Path $scripts "_rag5060-common.ps1")

if (-not (Test-DockerComposeAvailable)) {
    Write-Host @"

Docker Compose не найден.
Нужны Windows 10/11, WSL2 и Docker Desktop:
  https://docs.docker.com/desktop/setup/install/windows-install/
Тихая установка Docker этим скриптом не выполняется.
"@ -ForegroundColor Yellow
    throw "docker compose unavailable"
}

function New-Secret([int]$Len = 32) {
    $bytes = New-Object byte[] $Len
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    return ([Convert]::ToBase64String($bytes) -replace "[^a-zA-Z0-9]", "x").Substring(0, [Math]::Min(40, $Len))
}

$faHit = Find-FastaggUrl -Explicit $FastaggUrl
$faUrl = if ($faHit) { $faHit.Url } else { "http://host.docker.internal:11435" }
$pgPass = New-Secret 24
$adminPass = New-Secret 16
$session = New-Secret 40

$existingEnv = Join-Path $app ".env"
$existingMap = @{}
if (Test-Path $existingEnv) {
    try { $existingMap = Read-DotEnv $existingEnv } catch {}
    if ($existingMap["ADMIN_PASSWORD"]) { $adminPass = $existingMap["ADMIN_PASSWORD"] }
    if ($existingMap["SESSION_SECRET"]) { $session = $existingMap["SESSION_SECRET"] }
    if ($existingMap["POSTGRES_PASSWORD"]) { $pgPass = $existingMap["POSTGRES_PASSWORD"] }
}

$dataRootSlash = ($DataRoot -replace "\\", "/")
$inboxSlash = ($InboxPath -replace "\\", "/")
$lines = @(
    "COMPOSE_PROJECT_NAME=$ComposeProjectName",
    "RAG_DATA_ROOT=$dataRootSlash",
    "RAG_UI_PORT=$UiPort",
    "IMPORT_INBOX_HOST=$inboxSlash",
    "IMPORT_INBOX_HOST_HINT=$inboxSlash",
    "IMPORT_INBOX=/var/lib/rag/inbox",
    "INBOX_WATCH=1",
    "POSTGRES_USER=rag",
    "POSTGRES_PASSWORD=$pgPass",
    "POSTGRES_DB=rag",
    "ADMIN_LOGIN=admin",
    "ADMIN_PASSWORD=$adminPass",
    "SESSION_SECRET=$session",
    "FASTAGG_URL=$faUrl",
    "OLLAMA_NO_CLOUD=1",
    "RAG_COMPOSE_BIND=1",
    "RAG_VERSION=$(Get-Content (Join-Path $app 'VERSION') -ErrorAction SilentlyContinue)"
)
$composeExtra = @()
if ($DatabaseUrl) {
    $lines += "DATABASE_URL=$DatabaseUrl"
    $composeExtra += @("-f", "docker-compose.external-db.yml")
} else {
    $lines += "DATABASE_URL=postgresql+psycopg://rag:${pgPass}@postgres:5432/rag"
}
if ($QdrantUrl) {
    $lines += "QDRANT_URL=$QdrantUrl"
    $composeExtra += @("-f", "docker-compose.external-qdrant.yml")
} else {
    $lines += "QDRANT_URL=http://qdrant:6333"
}

$ragEnv = Join-Path $DataRoot "config\rag.env"
Set-Content -Path $ragEnv -Value ($lines -join "`n") -Encoding UTF8
Copy-Item $ragEnv $existingEnv -Force

# Registry for fastagg start-stack integration
try {
    New-Item -Path "HKLM:\Software\RAG5060" -Force | Out-Null
    Set-ItemProperty -Path "HKLM:\Software\RAG5060" -Name "InstallDir" -Value $InstallRoot
    Set-ItemProperty -Path "HKLM:\Software\RAG5060" -Name "DataRoot" -Value $DataRoot
    Set-ItemProperty -Path "HKLM:\Software\RAG5060" -Name "UiPort" -Value $UiPort
    Set-ItemProperty -Path "HKLM:\Software\RAG5060" -Name "AppPath" -Value $app
} catch {
    Write-Host "WARN: не удалось записать HKLM\Software\RAG5060 (нужны права admin): $($_.Exception.Message)" -ForegroundColor Yellow
}

# Offline images
$offline = Join-Path $DataRoot "offline"
if (Test-Path $offline) {
    Get-ChildItem $offline -Filter "*.tar" -ErrorAction SilentlyContinue | ForEach-Object {
        Write-Host "docker load $($_.Name)"
        docker load -i $_.FullName | Out-Host
    }
}

if ($OpenFirewallLan) {
    $rule = "RAG5060-UI-$UiPort"
    cmd /c "netsh advfirewall firewall delete rule name=$rule" | Out-Null
    cmd /c "netsh advfirewall firewall add rule name=$rule dir=in action=allow protocol=TCP localport=$UiPort profile=any" | Out-Null
}

$env:COMPOSE_PROJECT_NAME = $ComposeProjectName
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
$ok = Wait-HttpOk -Url "$ui/api/health" -TimeoutSec 240
if (-not $ok) { throw "API не стал healthy: $ui/api/health" }

if (-not $SkipSmoke) {
    try {
        $sess = New-Object Microsoft.PowerShell.Commands.WebRequestSession
        Invoke-RestMethod -Uri "$ui/api/auth/login" -Method POST -ContentType "application/json" `
            -Body (@{ login = "admin"; password = $adminPass } | ConvertTo-Json) -WebSession $sess | Out-Null
        Write-Host "Smoke OK" -ForegroundColor Green
    } catch {
        Write-Host "Smoke login FAIL: $($_.Exception.Message)" -ForegroundColor Yellow
    }
}

Write-Host ""
Write-Host "Готово. UI: $ui  login=admin  (пароль в $ragEnv)" -ForegroundColor Cyan
Write-Host "Inbox: $InboxPath"
try { Start-Process $ui } catch {}

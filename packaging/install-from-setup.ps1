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
    [switch]$OpenFirewallLan,
    [switch]$Silent,
    [switch]$SkipPrereqGui,
    [switch]$PreferBuild,
    [switch]$SkipStack
)

$ErrorActionPreference = "Stop"
$InstallRoot = $InstallRoot.TrimEnd("\", "/")
if (-not $DataRoot) { $DataRoot = $InstallRoot }
if (-not $InboxPath) { $InboxPath = Join-Path $DataRoot "inbox" }

$app = Join-Path $InstallRoot "app"
$scripts = Join-Path $app "scripts"
$winScripts = Join-Path $scripts "windows"
$logDir = Join-Path $DataRoot "logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$installLog = Join-Path $logDir ("install-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".log")

function Write-InstallLog([string]$m) {
    $line = "$(Get-Date -Format o) $m"
    Add-Content $installLog $line -Encoding utf8
    Write-Host $line
}

if (-not (Test-Path (Join-Path $app "docker-compose.yml"))) {
    throw "Не найден docker-compose.yml в $app"
}

foreach ($d in @(
        "data\postgres", "data\qdrant", "data\valkey", "data\rag",
        "data\rag\host-control",
        "inbox\processed", "inbox\failed", "models", "backups", "logs", "offline", "config"
    )) {
    New-Item -ItemType Directory -Force -Path (Join-Path $DataRoot $d) | Out-Null
}
if ($InboxPath -and ($InboxPath -ne (Join-Path $DataRoot "inbox"))) {
    New-Item -ItemType Directory -Force -Path (Join-Path $InboxPath "processed") | Out-Null
    New-Item -ItemType Directory -Force -Path (Join-Path $InboxPath "failed") | Out-Null
}

. (Join-Path $scripts "_rag5060-common.ps1")

if ($env:RAG5060_SKIP_STACK -eq "1") { $SkipStack = $true }

# Optional interactive system check (wizard UX)
if (-not $Silent -and -not $SkipPrereqGui -and -not $SkipStack -and (Test-Path (Join-Path $winScripts "SystemCheck-Gui.ps1"))) {
    Write-InstallLog "SystemCheck-Gui…"
    $p = Start-Process -FilePath "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" `
        -ArgumentList @("-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $winScripts "SystemCheck-Gui.ps1"), "-LogDir", $logDir) `
        -Wait -PassThru -WindowStyle Normal
    if ($p.ExitCode -ne 0) { throw "Проверка системы отменена или не пройдена (exit $($p.ExitCode))" }
}

if (-not (Test-DockerComposeAvailable)) {
    $ensure = Join-Path $winScripts "Ensure-Prerequisites.ps1"
    if (Test-Path $ensure) {
        Write-InstallLog "Docker недоступен — Ensure-Prerequisites StartDocker/InstallDocker"
        $p = Start-Process powershell -ArgumentList @(
            "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
            "-File", $ensure, "-Action", "All", "-LogPath", $installLog, "-Quiet"
        ) -Wait -PassThru -WindowStyle Hidden
        Write-InstallLog "Ensure-Prerequisites exit=$($p.ExitCode)"
    }
}
if (-not (Test-DockerComposeAvailable)) {
    throw "Docker Compose недоступен. Установите Docker Desktop и повторите."
}

function New-Secret([int]$Len = 32) {
    # Cryptographically strong; alphanumeric only for .env / connection strings
    $bytes = New-Object byte[] ([Math]::Max($Len, 32))
    [System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $alphabet = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    $chars = for ($i = 0; $i -lt $Len; $i++) {
        $alphabet[[int]($bytes[$i] % $alphabet.Length)]
    }
    return -join $chars
}

function Set-AdminPasswordFile([string]$Path, [string]$Login, [string]$Password) {
    $dir = Split-Path $Path
    New-Item -ItemType Directory -Force -Path $dir | Out-Null
    $body = @"
# RAG5060 admin credentials — keep private. Generated at install.
login=$Login
password=$Password
created=$(Get-Date -Format o)
"@
    Set-Content -Path $Path -Value $body -Encoding utf8
    try {
        $acl = Get-Acl $Path
        $acl.SetAccessRuleProtection($true, $false)
        $user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
        $rule = New-Object System.Security.AccessControl.FileSystemAccessRule(
            $user, "FullControl", "Allow"
        )
        $acl.ResetAccessRule($rule)
        Set-Acl -Path $Path -AclObject $acl
    } catch {
        Write-InstallLog "WARN ACL admin-password.txt: $($_.Exception.Message)"
    }
}

$faHit = Find-FastaggUrl -Explicit $FastaggUrl -ForDocker
$faDegraded = -not [bool]$faHit
$faUrl = if ($faHit) { ConvertTo-DockerHostUrl $faHit.Url } else { "http://host.docker.internal:11435" }
if ($faDegraded) {
    Write-InstallLog "WARN: fastagg не найден — degraded mode. Установите агрегатор: https://github.com/Scykorr/fast_aggregation/releases"
} else {
    Write-InstallLog "fastagg probed=$($faHit.Probed) compose_url=$faUrl"
}

# Zero-touch secrets:
# - ADMIN: always admin/admin on clean install; NEVER rotate on upgrade (keep rag.env value —
#   user may already be logged in with a previously generated password from v0.3.0).
# - POSTGRES_PASSWORD / SESSION_SECRET: RNG on first install; reuse on upgrade.
$pgPass = New-Secret 32
$adminPass = "admin"
$session = New-Secret 48
$secretsFromExisting = $false
$adminFromExisting = $false

$existingEnv = Join-Path $app ".env"
$existingMap = @{}
foreach ($cand in @((Join-Path $DataRoot "config\rag.env"), $existingEnv)) {
    if (-not (Test-Path $cand)) { continue }
    try {
        $m = Read-DotEnv $cand
        foreach ($k in $m.Keys) { $existingMap[$k] = $m[$k] }
    } catch {}
}
if ($existingMap["ADMIN_PASSWORD"]) {
    $adminPass = $existingMap["ADMIN_PASSWORD"]
    $adminFromExisting = $true
    $secretsFromExisting = $true
}
if ($existingMap["SESSION_SECRET"]) { $session = $existingMap["SESSION_SECRET"]; $secretsFromExisting = $true }
if ($existingMap["POSTGRES_PASSWORD"]) { $pgPass = $existingMap["POSTGRES_PASSWORD"]; $secretsFromExisting = $true }
if ($secretsFromExisting) {
    Write-InstallLog "Secrets reused from existing config\rag.env (upgrade); admin_preserved=$adminFromExisting"
} else {
    Write-InstallLog "First install: ADMIN_PASSWORD=admin (default); POSTGRES/SESSION generated"
}
# Explicit -ComposeProjectName / -UiPort from Setup win over old env
if (-not $PSBoundParameters.ContainsKey("ComposeProjectName") -and $existingMap["COMPOSE_PROJECT_NAME"]) {
    $ComposeProjectName = $existingMap["COMPOSE_PROJECT_NAME"]
}
if (-not $PSBoundParameters.ContainsKey("UiPort") -and $existingMap["RAG_UI_PORT"]) {
    $UiPort = [int]$existingMap["RAG_UI_PORT"]
}

$ver = ""
try { $ver = (Get-Content (Join-Path $app "VERSION") -Raw).Trim() } catch {}
$dataRootSlash = ($DataRoot -replace "\\", "/")
$inboxSlash = ($InboxPath -replace "\\", "/")
$lines = @(
    "COMPOSE_PROJECT_NAME=$ComposeProjectName",
    "RAG_DATA_ROOT=$dataRootSlash",
    "RAG_UI_PORT=$UiPort",
    "RAG_IMAGE_TAG=$ver",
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
    "RAG_VERSION=$ver"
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

$adminFile = Join-Path $DataRoot "config\admin-password.txt"
Set-AdminPasswordFile -Path $adminFile -Login "admin" -Password $adminPass
Write-InstallLog "Admin password written to $adminFile (ACL: current user)"

# Copy release.json into config if present
$relSrc = Join-Path $app "packaging\release.json"
if (Test-Path $relSrc) {
    Copy-Item $relSrc (Join-Path $DataRoot "config\release.json") -Force
}

try {
    New-Item -Path "HKLM:\Software\RAG5060" -Force | Out-Null
    Set-ItemProperty -Path "HKLM:\Software\RAG5060" -Name "InstallDir" -Value $InstallRoot
    Set-ItemProperty -Path "HKLM:\Software\RAG5060" -Name "DataRoot" -Value $DataRoot
    Set-ItemProperty -Path "HKLM:\Software\RAG5060" -Name "UiPort" -Value $UiPort
    Set-ItemProperty -Path "HKLM:\Software\RAG5060" -Name "AppPath" -Value $app
    Set-ItemProperty -Path "HKLM:\Software\RAG5060" -Name "Version" -Value $ver
    Set-ItemProperty -Path "HKLM:\Software\RAG5060" -Name "ComposeProjectName" -Value $ComposeProjectName
} catch {
    Write-InstallLog "WARN: HKLM\Software\RAG5060: $($_.Exception.Message)"
}

# Scheduled task: update watcher (zero-touch apply from UI)
try {
    $watch = Join-Path $winScripts "Watch-UpdateRequest.ps1"
    if (Test-Path $watch) {
        $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$watch`" -InstallRoot `"$InstallRoot`""
        $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1) -RepetitionDuration ([TimeSpan]::MaxValue)
        $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Highest
        Register-ScheduledTask -TaskName "RAG5060-UpdateWatch" -Action $action -Trigger $trigger -Principal $principal -Force | Out-Null
        Write-InstallLog "ScheduledTask RAG5060-UpdateWatch registered"
    }
} catch {
    Write-InstallLog "WARN schedule: $($_.Exception.Message)"
}

$offline = Join-Path $DataRoot "offline"
if (Test-Path $offline) {
    Get-ChildItem $offline -Filter "*.tar" -ErrorAction SilentlyContinue | ForEach-Object {
        Write-InstallLog "docker load $($_.Name)"
        docker load -i $_.FullName | Out-Null
    }
}

if ($OpenFirewallLan) {
    $rule = "RAG5060-UI-$UiPort"
    cmd /c "netsh advfirewall firewall delete rule name=$rule" | Out-Null
    cmd /c "netsh advfirewall firewall add rule name=$rule dir=in action=allow protocol=TCP localport=$UiPort profile=any" | Out-Null
}

$env:COMPOSE_PROJECT_NAME = $ComposeProjectName
$env:RAG_IMAGE_TAG = $ver

if ($SkipStack) {
    Write-InstallLog "SkipStack=1 — layout/registry only (CI install-test)"
    Write-Host "SkipStack: files and registry written; Docker not started."
    exit 0
}

$stackScript = Join-Path $winScripts "Install-Stack.ps1"
$stackOk = $false
# Progress GUI even under -Silent (Setup /SILENT): user sees stack progress, no hang.
# -Silent only suppresses final MessageBox / auto-browser; -SkipStack skips Docker entirely.
if ((-not $SkipStack) -and (Test-Path (Join-Path $winScripts "Install-Progress-Gui.ps1"))) {
    Write-InstallLog "Install-Progress-Gui… (Silent=$Silent)"
    $guiArgs = @(
        "-NoProfile", "-ExecutionPolicy", "Bypass",
        "-File", (Join-Path $winScripts "Install-Progress-Gui.ps1"),
        "-AppPath", $app, "-LogDir", $logDir, "-ImageTag", $ver
    )
    $p = Start-Process powershell -ArgumentList $guiArgs -Wait -PassThru -WindowStyle Normal
    $stackOk = ($p.ExitCode -eq 0)
    Write-InstallLog "Install-Progress-Gui exit=$($p.ExitCode)"
} elseif (Test-Path $stackScript) {
    $extra = @()
    if ($PreferBuild) { $extra += "-PreferBuild" }
    $p = Start-Process powershell -ArgumentList (@(
            "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
            "-File", $stackScript, "-AppPath", $app, "-LogPath", $installLog, "-ImageTag", $ver
        ) + $extra) -Wait -PassThru -WindowStyle Hidden
    $stackOk = ($p.ExitCode -eq 0)
    Write-InstallLog "Install-Stack exit=$($p.ExitCode)"
} else {
    # Legacy fallback
    Push-Location $app
    try {
        $argv = @("compose", "-f", "docker-compose.yml", "-f", "docker-compose.fastagg.yml", "-f", "docker-compose.bind.yml") + $composeExtra + @("up", "-d", "--build")
        & docker @argv 2>&1 | ForEach-Object { Write-InstallLog "$_" }
        $stackOk = ($LASTEXITCODE -eq 0)
    } finally { Pop-Location }
}

if (-not $stackOk) { throw "Не удалось поднять стек. Лог: $installLog" }

# L1k rollback drill: packaging/FORCE_FAIL_HEALTH → stop stack so updater health fails
# (Inno Setup still exits 0 if [Run] fails — updater must see unhealthy UI.)
if (Test-Path (Join-Path $app "packaging\FORCE_FAIL_HEALTH")) {
    Write-InstallLog "FORCE_FAIL_HEALTH present — stopping stack to simulate post-up failure"
    try {
        Push-Location $app
        $env:COMPOSE_PROJECT_NAME = $ComposeProjectName
        & docker compose -f docker-compose.yml -f docker-compose.fastagg.yml -f docker-compose.bind.yml stop 2>&1 |
            ForEach-Object { Write-InstallLog "$_" }
    } catch {
        Write-InstallLog "FORCE_FAIL stop warn: $($_.Exception.Message)"
    } finally { Pop-Location }
    $statusPath = Join-Path $DataRoot "data\rag\host-control\last-install-status.json"
    New-Item -ItemType Directory -Force -Path (Split-Path $statusPath) | Out-Null
    (@{ ok = $false; reason = "FORCE_FAIL_HEALTH"; at = (Get-Date).ToString("o") } | ConvertTo-Json) |
        Set-Content $statusPath -Encoding utf8
    throw "forced health failure (FORCE_FAIL_HEALTH)"
}

$ui = "http://127.0.0.1:$UiPort"
Write-InstallLog "Wait healthy $ui/api/health …"
$ok = Wait-RagHealthy -UiBase $ui -TimeoutSec 240
if (-not $ok) {
    # One last plain HTTP probe for diagnostics
    try {
        $probe = Invoke-WebRequest -Uri "$ui/api/health" -UseBasicParsing -TimeoutSec 8
        Write-InstallLog "health probe status=$($probe.StatusCode) body=$($probe.Content.Substring(0, [Math]::Min(200, $probe.Content.Length)))"
    } catch {
        Write-InstallLog "health probe FAIL: $($_.Exception.Message)"
    }
    throw "API не стал healthy: $ui/api/health"
}
Write-InstallLog "health OK"

$health = $null
try { $health = Invoke-RestMethod -Uri "$ui/api/health" -TimeoutSec 10 } catch {}
$embedWarn = $false
if ($health -and $health.PSObject.Properties.Name -contains "embedder") {
    $emb = "$($health.embedder)"
    if ($emb -match "cpu|fallback") { $embedWarn = $true }
}

$checks = [ordered]@{
    health = $true
    fastagg = -not $faDegraded
    embedder_gpu = -not $embedWarn
    smoke = $false
}
if (-not $SkipSmoke) {
    try {
        $sess = New-Object Microsoft.PowerShell.Commands.WebRequestSession
        Invoke-RestMethod -Uri "$ui/api/auth/login" -Method POST -ContentType "application/json" `
            -Body (@{ login = "admin"; password = $adminPass } | ConvertTo-Json) -WebSession $sess | Out-Null
        $checks.smoke = $true
        Write-InstallLog "Smoke login OK"
        try {
            $chat = Invoke-RestMethod -Uri "$ui/api/chat" -Method POST -ContentType "application/json" -WebSession $sess `
                -Body (@{ question = "ping smoke install"; session_id = $null } | ConvertTo-Json)
            $ans = if ($chat.answer) { $chat.answer } elseif ($chat.message) { $chat.message } else { ($chat | ConvertTo-Json -Compress) }
            Write-InstallLog ("Smoke chat: " + (($ans + "")).Substring(0, [Math]::Min(240, (($ans + "").Length))))
            $checks.smoke_chat = $true
        } catch {
            Write-InstallLog "Smoke chat WARN: $($_.Exception.Message)"
            $checks.smoke_chat = $false
        }
    } catch {
        Write-InstallLog "Smoke login FAIL: $($_.Exception.Message)"
    }
}

$summary = Join-Path $logDir "install-summary.json"
($checks | ConvertTo-Json) | Set-Content $summary -Encoding utf8

$msg = "Готово.`nUI: $ui`nInbox: $InboxPath`n`nЛогин: admin`n"
if ($adminFromExisting) {
    $msg += "Пароль: без изменений (сохранён из предыдущей установки).`nСм. также:`n$adminFile`n"
} elseif ($adminPass -eq "admin") {
    $msg += "Пароль: admin`n(можно сменить в UI: Профиль → Сменить пароль)`n"
} else {
    $msg += "Пароль: $adminPass`n`nПароль также сохранён в:`n$adminFile`n"
}
if ($faDegraded) {
    $msg += "`n⚠ Fastagg не найден — RAG в degraded mode. Установите/запустите агрегатор.`nhttps://github.com/Scykorr/fast_aggregation/releases`n"
}
if ($embedWarn) {
    $msg += "`n⚠ Embedder на CPU/fallback — в UI агрегатора выберите GPU-модель.`n"
}
$msg += "`nЛог: $installLog"
# Wizard finish: show credentials on interactive install. Silent → console + admin-password.txt only.
Write-Host $msg -ForegroundColor Cyan
if (-not $Silent) {
    try {
        Add-Type -AssemblyName System.Windows.Forms
        [System.Windows.Forms.MessageBox]::Show($msg, "RAG5060 — установка завершена") | Out-Null
    } catch {}
    try { Start-Process $ui } catch {}
}

$statusPath = Join-Path $DataRoot "data\rag\host-control\last-install-status.json"
New-Item -ItemType Directory -Force -Path (Split-Path $statusPath) | Out-Null
(@{
    ok = $true
    ui = $ui
    version = $ver
    checks = $checks
    secrets_reused = $secretsFromExisting
    at = (Get-Date).ToString("o")
} | ConvertTo-Json -Depth 5) | Set-Content $statusPath -Encoding utf8

Write-InstallLog "Done UI=$ui"
Write-Host "Готово. UI: $ui  login=admin  password → $adminFile" -ForegroundColor Cyan

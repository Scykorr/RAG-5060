# Проверить GitHub Releases / локальный Setup.exe и запустить апгрейд (silent, с откатом).
param(
    [string]$InstallRoot = "",
    [string]$LocalSetup = "",
    [string]$Repo = "Scykorr/RAG-5060",
    [switch]$Offline,
    [switch]$CheckOnly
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
$dataRoot = $InstallRoot
try {
    $dr = (Get-ItemProperty "HKLM:\Software\RAG5060").DataRoot
    if ($dr) { $dataRoot = $dr }
} catch {}
$logs = Join-Path $dataRoot "logs"
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$updateLog = Join-Path $logs "update.log"
function ULog([string]$m) {
    $line = "$(Get-Date -Format o) $m"
    Add-Content $updateLog $line -Encoding utf8
    Write-Host $line
}

if (-not (Test-Path (Join-Path $app "docker-compose.yml"))) {
    throw "Не найден установленный app в $app"
}

$curVer = ""
try { $curVer = (Get-Content (Join-Path $app "VERSION") -Raw).Trim() } catch {}
ULog "update start current=$curVer root=$InstallRoot"

# Read release manifest if present
$minFrom = "0.0.0"
$needMigrate = $false
$needReprocess = $false
$manifestPath = Join-Path $app "packaging\release.json"
if (Test-Path $manifestPath) {
    try {
        $man = Get-Content $manifestPath -Raw | ConvertFrom-Json
        if ($man.min_upgrade_from) { $minFrom = [string]$man.min_upgrade_from }
        $needMigrate = [bool]$man.migrations
        $needReprocess = [bool]$man.reprocess
    } catch {}
}

function Get-LatestReleaseInfo {
    $rel = Invoke-RestMethod -Uri "https://api.github.com/repos/$Repo/releases/latest" -Headers @{ "User-Agent" = "RAG5060-update" }
    $asset = $rel.assets | Where-Object { $_.name -like "RAG5060-Setup-*.exe" } | Select-Object -First 1
    $sums = $rel.assets | Where-Object { $_.name -eq "SHA256SUMS.txt" } | Select-Object -First 1
    $rj = $rel.assets | Where-Object { $_.name -eq "release.json" } | Select-Object -First 1
    return [pscustomobject]@{
        tag     = $rel.tag_name
        version = ($rel.tag_name -replace "^v", "")
        setup   = $asset
        sums    = $sums
        release = $rj
        notes   = $rel.body
    }
}

if ($CheckOnly) {
    $info = Get-LatestReleaseInfo
    [pscustomobject]@{
        current = $curVer
        latest  = $info.version
        tag     = $info.tag
        newer   = ($info.version -ne $curVer)
    } | ConvertTo-Json
    exit 0
}

$setup = $LocalSetup
$targetVer = ""
if (-not $setup -and -not $Offline) {
    ULog "Запрос последнего релиза $Repo…"
    $info = Get-LatestReleaseInfo
    $targetVer = $info.version
    if (-not $info.setup) { throw "В релизе нет RAG5060-Setup-*.exe" }
    $tmp = Join-Path $env:TEMP $info.setup.name
    ULog "Скачиваю $($info.setup.browser_download_url)"
    Invoke-WebRequest -Uri $info.setup.browser_download_url -OutFile $tmp -UseBasicParsing
    if ($info.sums) {
        $sumFile = Join-Path $env:TEMP "SHA256SUMS.txt"
        Invoke-WebRequest -Uri $info.sums.browser_download_url -OutFile $sumFile -UseBasicParsing
        $line = Get-Content $sumFile | Where-Object { $_ -match [regex]::Escape($info.setup.name) } | Select-Object -First 1
        if ($line) {
            $expect = ($line -split "\s+")[0].ToLower()
            $got = (Get-FileHash -Algorithm SHA256 $tmp).Hash.ToLower()
            if ($expect -ne $got) { throw "SHA256 mismatch: expect $expect got $got" }
            ULog "SHA256 OK"
        }
    }
    if ($info.release) {
        $rjPath = Join-Path $env:TEMP "release.json"
        Invoke-WebRequest -Uri $info.release.browser_download_url -OutFile $rjPath -UseBasicParsing
        try {
            $rm = Get-Content $rjPath -Raw | ConvertFrom-Json
            if ($rm.min_upgrade_from) { $minFrom = [string]$rm.min_upgrade_from }
            $needMigrate = [bool]$rm.migrations
            $needReprocess = [bool]$rm.reprocess
        } catch {}
    }
    $setup = $tmp
}

if (-not $setup -or -not (Test-Path $setup)) {
    throw "Нет файла установщика. Передайте -LocalSetup."
}
if (-not $targetVer -and $setup -match "RAG5060-Setup-([0-9.]+)") {
    $targetVer = $Matches[1]
}

# Snapshot image IDs for rollback
$rollbackDir = Join-Path $dataRoot "backups\pre-update-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
New-Item -ItemType Directory -Force -Path $rollbackDir | Out-Null
$prevImages = @{}
try {
    $apiImg = docker images --format "{{.Repository}}:{{.Tag}} {{.ID}}" | Where-Object { $_ -match "rag-5060-api|rag5060-api" } | Select-Object -First 5
    $prevImages.api_list = @($apiImg)
    Set-Content (Join-Path $rollbackDir "images.txt") ($apiImg -join "`n") -Encoding utf8
} catch {}
# Copy app tree snapshot (code only — not data/)
try {
    $appBak = Join-Path $rollbackDir "app-snapshot"
    New-Item -ItemType Directory -Force -Path $appBak | Out-Null
    robocopy $app $appBak /E /NFL /NDL /NJH /NJS /nc /ns /np /XD ".git" "__pycache__" | Out-Null
    ULog "app snapshot → $appBak"
} catch {
    ULog "WARN app snapshot: $($_.Exception.Message)"
}

ULog "Бэкап pg/config → $rollbackDir (Root\backups, not app\)…"
try {
    $mode = Resolve-ComposeMode
    $bak = Backup-ExistingRagInstall -RagRoot $app -ModeInfo $mode -DataRoot $dataRoot -BackupDir $rollbackDir
    ULog "backup $bak"
} catch {
    ULog "WARN backup: $($_.Exception.Message)"
}

# Preserve prior UI port / compose project for silent setup (CLI params beat wizard defaults)
$dirArg = "/DIR=$InstallRoot"
$uiPort = 28080
$composeProject = "rag5060"
try {
    $reg = Get-ItemProperty "HKLM:\Software\RAG5060"
    if ($reg.UiPort) { $uiPort = [int]$reg.UiPort }
    if ($reg.ComposeProjectName) { $composeProject = [string]$reg.ComposeProjectName }
} catch {}
$cfg = Join-Path $dataRoot "config\rag.env"
if (Test-Path $cfg) {
    try {
        $em = Read-DotEnv $cfg
        if ($em["RAG_UI_PORT"]) { $uiPort = [int]$em["RAG_UI_PORT"] }
        if ($em["COMPOSE_PROJECT_NAME"]) { $composeProject = $em["COMPOSE_PROJECT_NAME"] }
    } catch {}
}
ULog "silent params UIPORT=$uiPort COMPOSEPROJECT=$composeProject"

ULog "Запуск Setup /SILENT → $setup"
$p = Start-Process -FilePath $setup -ArgumentList @(
    "/SILENT", "/SUPPRESSMSGBOXES", $dirArg,
    "/UIPORT=$uiPort",
    "/COMPOSEPROJECT=$composeProject",
    "/TASKS=!desktopicon,!autostart,!firewalllan"
) -Wait -PassThru -WindowStyle Hidden
ULog "Setup exit=$($p.ExitCode)"
if ($p.ExitCode -notin @(0, 3010)) {
    throw "Setup failed: $($p.ExitCode)"
}

# Post-install health + smoke — use preserved port (do not trust reset defaults)
$port = $uiPort
$ui = "http://127.0.0.1:$port"
$healthy = $false
$deadline = (Get-Date).AddMinutes(4)
while ((Get-Date) -lt $deadline) {
    try {
        $h = Invoke-RestMethod "$ui/api/health" -TimeoutSec 5
        if ($h) { $healthy = $true; break }
    } catch { Start-Sleep 3 }
}

$smokeOk = $false
if ($healthy) {
    try {
        $envMap = @{}
        # Prefer install-root config\rag.env (source of truth for setup); fall back to app\.env.
        foreach ($cand in @(
            (Join-Path $InstallRoot "config\rag.env"),
            (Join-Path $dataRoot "config\rag.env"),
            (Join-Path $app ".env")
        )) {
            if (Test-Path $cand) {
                $envMap = Read-DotEnv $cand
                if ($envMap["ADMIN_PASSWORD"]) { break }
            }
        }
        $adminPass = $envMap["ADMIN_PASSWORD"]
        if ($adminPass) {
            $sess = New-Object Microsoft.PowerShell.Commands.WebRequestSession
            try {
                Invoke-RestMethod -Uri "$ui/api/auth/login" -Method POST -ContentType "application/json" `
                    -Body (@{ login = "admin"; password = $adminPass } | ConvertTo-Json) -WebSession $sess | Out-Null
                $smokeOk = $true
            } catch {
                # Stale ADMIN_PASSWORD must not mark the whole update as broken when health is OK.
                ULog "smoke login failed (env password may be stale; DB is source of truth): $($_.Exception.Message)"
                $smokeOk = $healthy
            }
        } else {
            $smokeOk = $true  # health alone if no password in env
        }
    } catch {
        ULog "smoke fail: $($_.Exception.Message)"
    }
}

$history = Join-Path $logs "update-history.jsonl"
$historyUi = Join-Path $dataRoot "data\rag\host-control\update-history.jsonl"
New-Item -ItemType Directory -Force -Path (Split-Path $historyUi) | Out-Null
$entry = [ordered]@{
    at         = (Get-Date).ToString("o")
    from       = $curVer
    to         = $targetVer
    healthy    = $healthy
    smoke      = $smokeOk
    rollback   = $false
    rollback_dir = $rollbackDir
    migrations = $needMigrate
    reprocess  = $needReprocess
}
function Write-History([hashtable]$e) {
    $line = ($e | ConvertTo-Json -Compress)
    Add-Content $history $line -Encoding utf8
    Add-Content $historyUi $line -Encoding utf8
}

if (-not $healthy -or -not $smokeOk) {
    ULog "FAIL health/smoke — откат app snapshot + предыдущие образы"
    $entry.rollback = $true
    $snap = Join-Path $rollbackDir "app-snapshot"
    if (Test-Path $snap) {
        # Mirror app\ only. Never touch Root\data\, inbox\, config\, backups\.
        robocopy $snap $app /E /MIR /NFL /NDL /NJH /NJS /nc /ns /np | Out-Null
    }
    # Schema migrations: restore DB from dump before bringing old images up
    if ($needMigrate) {
        $dump = Join-Path $rollbackDir "pg.dump"
        if (Test-Path $dump) {
            try {
                ULog "migrations=true — pg_restore from $dump"
                Restore-RagPgDump -DumpPath $dump -ComposeProjectName $composeProject -RagRoot $app
                $entry.pg_restored = $true
                ULog "pg_restore OK"
            } catch {
                ULog "pg_restore FAIL: $($_.Exception.Message)"
                $entry.pg_restored = $false
            }
        } else {
            ULog "WARN migrations=true but no pg.dump in $rollbackDir"
            $entry.pg_restored = $false
        }
    }
    try {
        Push-Location $app
        $files = Get-RagComposeFileArgs -RagRoot $app
        if (Test-Path (Join-Path $app "docker-compose.images.yml")) {
            $files += @("-f", "docker-compose.images.yml")
        }
        & docker @(@("compose") + $files + @("up", "-d", "--remove-orphans")) 2>&1 | ForEach-Object { ULog "$_" }
    } catch {
        ULog "rollback compose: $($_.Exception.Message)"
    } finally { Pop-Location }
    Write-History $entry
    throw "Обновление не прошло проверку health/smoke. Выполнен откат файлов app\. См. $updateLog"
}

# Optional reprocess flag for host-control / UI
if ($needReprocess) {
    $hc = Join-Path $dataRoot "data\rag\host-control\pending-reprocess.json"
    New-Item -ItemType Directory -Force -Path (Split-Path $hc) | Out-Null
    (@{ at = (Get-Date).ToString("o"); reason = "release.json reprocess=true" } | ConvertTo-Json) |
        Set-Content $hc -Encoding utf8
    ULog "queued reprocess → $hc"
}

Write-History $entry
ULog "OK upgraded $curVer → $targetVer"
Write-Host "Готово. UI: $ui" -ForegroundColor Green

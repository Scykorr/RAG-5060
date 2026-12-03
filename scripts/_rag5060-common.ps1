# Shared helpers for RAG-5060 install/start/update/doctor (Windows PowerShell).
$ErrorActionPreference = "Stop"

function Get-RagRoot {
    param([string]$Hint = "")
    if ($Hint -and (Test-Path (Join-Path $Hint "docker-compose.yml"))) { return (Resolve-Path $Hint).Path }
    $here = Split-Path -Parent $PSScriptRoot
    if (Test-Path (Join-Path $here "docker-compose.yml")) { return $here }
    throw "Не найден корень RAG-5060 (docker-compose.yml). Передайте -RagPath."
}

function Test-DockerComposeAvailable {
    try {
        & docker compose version *> $null
        return ($LASTEXITCODE -eq 0)
    } catch { return $false }
}

function Resolve-ComposeMode {
    param(
        [ValidateSet("", "docker", "wsl")]
        [string]$ComposeMode = "",
        [string]$Distro = "Ubuntu-24.04"
    )
    if ($ComposeMode -eq "docker") { return @{ Mode = "docker"; Distro = $Distro } }
    if ($ComposeMode -eq "wsl") { return @{ Mode = "wsl"; Distro = $Distro } }
    if (Test-DockerComposeAvailable) { return @{ Mode = "docker"; Distro = $Distro } }
    return @{ Mode = "wsl"; Distro = $Distro }
}

function ConvertTo-WslPath([string]$Path) {
    if ($Path -match '^([A-Za-z]):\\(.*)$') {
        $drive = $Matches[1].ToLower()
        $rest = ($Matches[2] -replace '\\', '/')
        return "/mnt/$drive/$rest"
    }
    return ($Path -replace '\\', '/')
}

function Get-RagComposeFileArgs {
    param([string]$RagRoot)
    $files = @("-f", "docker-compose.yml", "-f", "docker-compose.fastagg.yml")
    $envMap = @{}
    $envPath = Join-Path $RagRoot ".env"
    if (Test-Path $envPath) {
        try { $envMap = Read-DotEnv $envPath } catch {}
    }
    if ($envMap["RAG_DATA_ROOT"] -or $envMap["RAG_COMPOSE_BIND"] -eq "1") {
        if (Test-Path (Join-Path $RagRoot "docker-compose.bind.yml")) {
            $files += @("-f", "docker-compose.bind.yml")
        }
    }
    if ($envMap["DATABASE_URL"] -and ($envMap["DATABASE_URL"] -notmatch "@postgres:")) {
        if (Test-Path (Join-Path $RagRoot "docker-compose.external-db.yml")) {
            $files += @("-f", "docker-compose.external-db.yml")
        }
    }
    if ($envMap["QDRANT_URL"] -and ($envMap["QDRANT_URL"] -notmatch "://qdrant")) {
        if (Test-Path (Join-Path $RagRoot "docker-compose.external-qdrant.yml")) {
            $files += @("-f", "docker-compose.external-qdrant.yml")
        }
    }
    return $files
}

function Invoke-RagCompose {
    param(
        [string]$RagRoot,
        [hashtable]$ModeInfo,
        [string[]]$ComposeArgs
    )
    $files = Get-RagComposeFileArgs -RagRoot $RagRoot
    if ($ModeInfo.Mode -eq "docker") {
        Push-Location $RagRoot
        try {
            $argv = @("compose") + $files + $ComposeArgs
            # docker compose prints progress to stderr; do not treat as terminating error
            $prevEa = $ErrorActionPreference
            $ErrorActionPreference = "Continue"
            & docker @argv 2>&1 | ForEach-Object { Write-Host $_ }
            $code = $LASTEXITCODE
            $ErrorActionPreference = $prevEa
            if ($code -ne 0) { throw "docker compose завершился с кодом $code" }
        } finally { Pop-Location }
    } else {
        $wsl = ConvertTo-WslPath $RagRoot
        $fileJoined = ($files | ForEach-Object { if ($_ -match '\s') { "'$_'" } else { $_ } }) -join " "
        $joined = ($ComposeArgs | ForEach-Object {
            if ($_ -match '\s') { "'$_'" } else { $_ }
        }) -join " "
        $cmd = "cd `"$wsl`" && docker compose $fileJoined $joined"
        Write-Host "WSL $($ModeInfo.Distro): $cmd"
        wsl -d $ModeInfo.Distro -- bash -lc $cmd
        if ($LASTEXITCODE -ne 0) { throw "docker compose (WSL) завершился с кодом $LASTEXITCODE" }
    }
}

function Test-TcpPortFree([int]$Port) {
    $listeners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
    return -not [bool]$listeners
}

function Get-FreeGb([string]$Letter) {
    $d = Get-PSDrive -Name $Letter -ErrorAction SilentlyContinue
    if ($d) { return [math]::Round($d.Free / 1GB, 1) }
    return $null
}

function Get-RamGb {
    try {
        $m = Get-CimInstance Win32_ComputerSystem
        return [math]::Round($m.TotalPhysicalMemory / 1GB, 1)
    } catch { return $null }
}

function Get-GpuInfo {
    try {
        $raw = & nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $raw) { return $null }
        return ($raw | Select-Object -First 3)
    } catch { return $null }
}

function New-RandomSecret([int]$Len = 24) {
    $chars = (48..57 + 65..90 + 97..122 | ForEach-Object { [char]$_ })
    -join (1..$Len | ForEach-Object { $chars | Get-Random })
}

function Read-DotEnv([string]$Path) {
    $map = @{}
    if (-not (Test-Path $Path)) { return $map }
    Get-Content $Path -Encoding UTF8 | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#") -or ($line -notmatch "=")) { return }
        $k, $v = $line.Split("=", 2)
        $map[$k.Trim()] = $v.Trim().Trim('"').Trim("'")
    }
    return $map
}

function Write-DotEnvMerge {
    param(
        [string]$ExamplePath,
        [string]$TargetPath,
        [hashtable]$Overrides
    )
    $existing = Read-DotEnv $TargetPath
    $lines = Get-Content $ExamplePath -Encoding UTF8
    $out = New-Object System.Collections.Generic.List[string]
    $seen = @{}
    foreach ($line in $lines) {
        if ($line -match '^\s*([A-Za-z0-9_]+)\s*=') {
            $k = $Matches[1]
            $seen[$k] = $true
            if ($existing.ContainsKey($k) -and -not $Overrides.ContainsKey($k)) {
                $out.Add("$k=$($existing[$k])")
            } elseif ($Overrides.ContainsKey($k)) {
                $out.Add("$k=$($Overrides[$k])")
            } else {
                $out.Add($line)
            }
        } else {
            $out.Add($line)
        }
    }
    foreach ($k in $Overrides.Keys) {
        if (-not $seen.ContainsKey($k)) { $out.Add("$k=$($Overrides[$k])") }
    }
    # Preserve extra keys from existing .env
    foreach ($k in $existing.Keys) {
        if (-not $seen.ContainsKey($k) -and -not $Overrides.ContainsKey($k)) {
            $out.Add("$k=$($existing[$k])")
        }
    }
    $utf8 = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllLines($TargetPath, $out, $utf8)
}

function ConvertTo-DockerHostUrl([string]$Url) {
    # Host-loopback is reachable from the installer, not from containers.
    if (-not $Url) { return $Url }
    return ($Url -replace "://(127\.0\.0\.1|localhost)(?=[:/]|$)", "://host.docker.internal")
}

function Find-FastaggUrl {
    param(
        [string]$Explicit = "",
        [switch]$ForDocker
    )
    $candidates = @()
    if ($Explicit) { $candidates += $Explicit.TrimEnd("/") }
    # Prefer host.docker.internal first when writing compose env
    if ($ForDocker) {
        $candidates += @(
            "http://host.docker.internal:11435",
            "http://127.0.0.1:11435",
            "http://localhost:11435"
        )
    } else {
        $candidates += @(
            "http://127.0.0.1:11435",
            "http://localhost:11435",
            "http://host.docker.internal:11435"
        )
    }
    # Best-effort LAN: same /24 as first IPv4
    try {
        $ip = Get-NetIPAddress -AddressFamily IPv4 |
            Where-Object { $_.IPAddress -notlike "127.*" -and $_.PrefixOrigin -ne "WellKnown" } |
            Select-Object -First 1
        if ($ip) {
            $parts = $ip.IPAddress.Split(".")
            if ($parts.Count -eq 4) {
                $base = "$($parts[0]).$($parts[1]).$($parts[2])"
                foreach ($h in 1..5) { $candidates += "http://$base.$h:11435" }
            }
        }
    } catch {}
    foreach ($u in ($candidates | Select-Object -Unique)) {
        try {
            $r = Invoke-WebRequest -Uri "$u/fastagg/health" -UseBasicParsing -TimeoutSec 3
            if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 300) {
                $outUrl = if ($ForDocker) { ConvertTo-DockerHostUrl $u } else { $u }
                # host.docker.internal may not answer from Windows host probe — keep rewritten URL
                if ($ForDocker -and ($u -match '127\.0\.0\.1|localhost')) {
                    $outUrl = ConvertTo-DockerHostUrl $u
                }
                return @{ Url = $outUrl; Body = ($r.Content | ConvertFrom-Json); Probed = $u }
            }
        } catch { continue }
    }
    return $null
}

function Test-FastaggModern([object]$Health) {
    $emb = $Health.roles.embedding
    if (-not $emb) { return @{ Ok = $false; Reason = "нет roles.embedding" } }
    $has = @("n_ctx", "device", "placement") | Where-Object { $null -ne $emb.$_ -and "$($emb.$_)" -ne "" }
    if ($has.Count -ge 2) {
        return @{ Ok = $true; Reason = "health.embedding содержит $($has -join ', ')" }
    }
    return @{
        Ok = $false
        Reason = "старый fastagg: нет n_ctx/device/placement в embedding (нужен ≥ f59bdf7)"
    }
}

function Wait-HttpOk {
    param([string]$Url, [int]$TimeoutSec = 180)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 4
            if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 300) { return $true }
        } catch { Start-Sleep -Seconds 2 }
    }
    return $false
}

function Wait-RagHealthy {
    <#
      Wait until nginx proxies /api/health with ready=true (tolerates 502 right after recreate).
    #>
    param([string]$UiBase, [int]$TimeoutSec = 240)
    $url = "$($UiBase.TrimEnd('/'))/api/health"
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        try {
            $r = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 5
            if ($r.StatusCode -ge 200 -and $r.StatusCode -lt 300) {
                try {
                    $j = $r.Content | ConvertFrom-Json
                    if ($j.ready -eq $true) { return $true }
                } catch {
                    return $true
                }
            }
        } catch {
            # 502/connection refused while nginx/api restart — keep retrying
        }
        Start-Sleep -Seconds 3
    }
    return $false
}

function Test-ExistingRagInstall {
    param([string]$RagRoot)
    $hit = @{
        env = (Test-Path (Join-Path $RagRoot ".env"))
        containers = $false
        volumes = $false
    }
    try {
        $ps = & docker ps -a --filter "name=rag5060" --format "{{.Names}}" 2>$null
        $hit.containers = [bool]$ps
    } catch {}
    try {
        $vols = & docker volume ls --format "{{.Name}}" 2>$null | Where-Object { $_ -like "rag5060_*" }
        $hit.volumes = [bool]$vols
    } catch {}
    $hit.exists = [bool]($hit.env -or $hit.containers -or $hit.volumes)
    return $hit
}

function Backup-ExistingRagInstall {
    param(
        [string]$RagRoot,
        [hashtable]$ModeInfo,
        [string]$UiBase = "",
        [string]$DataRoot = "",
        [string]$BackupDir = ""
    )
    # Backups always under install/data root — never under app\ (so MIR rollback cannot wipe them).
    if (-not $DataRoot) {
        if ((Split-Path -Leaf $RagRoot) -eq "app") { $DataRoot = Split-Path $RagRoot }
        else { $DataRoot = $RagRoot }
    }
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    if ($BackupDir) { $dest = $BackupDir }
    else { $dest = Join-Path $DataRoot "backups\$stamp" }
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    $manifest = [ordered]@{ started_at = (Get-Date).ToString("o"); dest = $dest; data_root = $DataRoot; steps = @() }

    # .env + config\rag.env (secrets stay local under backups/)
    $envPath = Join-Path $RagRoot ".env"
    if (Test-Path $envPath) {
        Copy-Item $envPath (Join-Path $dest "dotenv.env") -Force
        $manifest.steps += "env_copied"
    }
    $ragEnvPath = Join-Path $DataRoot "config\rag.env"
    if (Test-Path $ragEnvPath) {
        Copy-Item $ragEnvPath (Join-Path $dest "rag.env") -Force
        $manifest.steps += "rag_env_copied"
    }

    $proj = "rag5060"
    try {
        if (Test-Path $envPath) {
            $em = Read-DotEnv $envPath
            if ($em["COMPOSE_PROJECT_NAME"]) { $proj = $em["COMPOSE_PROJECT_NAME"] }
        }
    } catch {}

    # pg_dump via running postgres container for this compose project
    try {
        $pg = & docker ps --filter "name=${proj}-postgres" --format "{{.Names}}" 2>$null | Select-Object -First 1
        if (-not $pg) {
            $pg = & docker ps --filter "name=rag5060-postgres" --format "{{.Names}}" 2>$null | Select-Object -First 1
        }
        if ($pg) {
            $dump = Join-Path $dest "pg.dump"
            & docker exec $pg pg_dump -U rag -d rag -Fc -f /tmp/rag.dump 2>$null
            & docker cp "${pg}:/tmp/rag.dump" $dump 2>$null
            if (Test-Path $dump) { $manifest.steps += "pg_dump"; $manifest.pg_container = $pg }
        } else {
            $manifest.steps += "pg_dump_skipped_no_container"
        }
    } catch {
        $manifest.steps += "pg_dump_error:$($_.Exception.Message)"
    }

    # Qdrant collections snapshot via API (best-effort, no wipe)
    try {
        $qc = & docker ps --filter "name=${proj}-qdrant" --format "{{.Names}}" 2>$null | Select-Object -First 1
        if (-not $qc) {
            $qc = & docker ps --filter "name=rag5060-qdrant" --format "{{.Names}}" 2>$null | Select-Object -First 1
        }
        if ($qc) {
            $cols = docker exec $qc wget -qO- http://127.0.0.1:6333/collections 2>$null
            if (-not $cols) { $cols = docker exec $qc curl -fsS http://127.0.0.1:6333/collections 2>$null }
            Set-Content (Join-Path $dest "qdrant-collections.json") -Value $cols -Encoding utf8
            $manifest.steps += "qdrant_collections_listed"
            try {
                $parsed = $cols | ConvertFrom-Json
                foreach ($name in @($parsed.result.collections.name)) {
                    if (-not $name) { continue }
                    docker exec $qc curl -fsS -X POST "http://127.0.0.1:6333/collections/$name/snapshots" 2>$null | Out-Null
                }
                $manifest.steps += "qdrant_snapshots_requested"
            } catch {
                $manifest.steps += "qdrant_snapshots_skipped"
            }
        }
    } catch {
        $manifest.steps += "qdrant_backup_error"
    }

    $manifest.finished_at = (Get-Date).ToString("o")
    ($manifest | ConvertTo-Json -Depth 5) | Set-Content (Join-Path $dest "manifest.json") -Encoding utf8
    return $dest
}

function Restore-RagPgDump {
    <#
      Restore custom-format dump into the project's postgres container (before up of old images).
      Used when release.json migrations=true and upgrade health/smoke failed.
    #>
    param(
        [string]$DumpPath,
        [string]$ComposeProjectName = "rag5060",
        [string]$RagRoot = ""
    )
    if (-not $DumpPath -or -not (Test-Path $DumpPath)) {
        throw "pg.dump not found: $DumpPath"
    }
    if ($RagRoot -and (Test-Path (Join-Path $RagRoot ".env"))) {
        try {
            $em = Read-DotEnv (Join-Path $RagRoot ".env")
            if ($em["COMPOSE_PROJECT_NAME"]) { $ComposeProjectName = $em["COMPOSE_PROJECT_NAME"] }
        } catch {}
    }
    $pg = & docker ps -a --filter "name=${ComposeProjectName}-postgres" --format "{{.Names}}" 2>$null | Select-Object -First 1
    if (-not $pg) { throw "postgres container for project $ComposeProjectName not found" }
    # Ensure container is up enough for restore
    & docker start $pg 2>$null | Out-Null
    $deadline = (Get-Date).AddMinutes(2)
    while ((Get-Date) -lt $deadline) {
        $ok = & docker exec $pg pg_isready -U rag 2>$null
        if ($LASTEXITCODE -eq 0) { break }
        Start-Sleep 3
    }
    & docker cp $DumpPath "${pg}:/tmp/rag_restore.dump"
    # Drop/recreate public schema objects via pg_restore --clean
    & docker exec $pg pg_restore -U rag -d rag --clean --if-exists -Fc /tmp/rag_restore.dump 2>&1 | Out-Null
    # pg_restore often exits 1 on benign warnings — check DB responds
    & docker exec $pg psql -U rag -d rag -c "SELECT 1" 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "pg_restore verification failed" }
    return $true
}

function Get-UiBase {
    param([string]$RagRoot)
    $envMap = Read-DotEnv (Join-Path $RagRoot ".env")
    $port = if ($envMap["RAG_UI_PORT"]) { $envMap["RAG_UI_PORT"] } else { "28080" }
    return "http://127.0.0.1:$port"
}

function Resolve-RagComposeProfileArgs {
    <#
      Default: core stack only (no --profile → Ollama container stays down).
      -WithOllama → --profile ollama. If fastagg is up, the flag is ignored unless -Force.
    #>
    param(
        [switch]$WithOllama,
        [switch]$Force,
        [string]$FastaggUrl = "",
        [object]$FastaggHit = $null
    )
    $fa = $FastaggHit
    if (-not $fa -and $FastaggUrl) { $fa = Find-FastaggUrl -Explicit $FastaggUrl }
    if (-not $fa -and $WithOllama) { $fa = Find-FastaggUrl -Explicit $FastaggUrl }

    $useOllama = $false
    if ($WithOllama) {
        if ($fa -and -not $Force) {
            Write-Host "ПРЕДУПРЕЖДЕНИЕ: fastagg найден ($($fa.Url)) — -WithOllama игнорируется (нужен -Force)." -ForegroundColor Yellow
            $useOllama = $false
        } elseif ($fa -and $Force) {
            Write-Host "ПРЕДУПРЕЖДЕНИЕ: fastagg + --profile ollama — конкуренция за VRAM; приоритет LLM у fastagg." -ForegroundColor Yellow
            $useOllama = $true
        } else {
            $useOllama = $true
        }
    }

    if ($useOllama) {
        return @{
            Args = @("--profile", "ollama")
            UseOllama = $true
            Fastagg = $fa
            Mode = "ollama"
        }
    }
    return @{
        Args = @()
        UseOllama = $false
        Fastagg = $fa
        Mode = "core"
    }
}

# Установка / идемпотентный подъём RAG-5060 в связке с fast_aggregation.
# По умолчанию: core без контейнера Ollama. -WithOllama → --profile ollama (если нет fastagg, либо -Force).
param(
    [string]$RagPath = "",
    [string]$FastaggUrl = "",
    [ValidateSet("", "docker", "wsl")]
    [string]$ComposeMode = "",
    [string]$Distro = "Ubuntu-24.04",
    [string]$ImportCorpus = "",
    [switch]$WithOllama,
    [switch]$Force,
    [switch]$SkipBootstrap,
    [switch]$SkipSmoke,
    [switch]$SkipBackup,
    [string]$ComposeProjectName = "",
    [int]$UiPort = 0
)

. (Join-Path $PSScriptRoot "_rag5060-common.ps1")

$root = Get-RagRoot -Hint $RagPath
$mode = Resolve-ComposeMode -ComposeMode $ComposeMode -Distro $Distro
$report = [ordered]@{
    step = "install"
    rag_root = $root
    compose_mode = $mode.Mode
    started_at = (Get-Date).ToString("o")
    checks = @()
    fastagg = $null
    smoke = $null
    ok = $false
}

function Add-Check([string]$Name, [bool]$Ok, [string]$Detail) {
    $script:report.checks += [ordered]@{ name = $Name; ok = $Ok; detail = $Detail }
    $color = if ($Ok) { "Green" } else { "Yellow" }
    Write-Host ("[{0}] {1}: {2}" -f ($(if ($Ok) { "OK" } else { "!!" }), $Name, $Detail)) -ForegroundColor $color
}

Write-Host "=== RAG-5060 install ===" -ForegroundColor Cyan
Write-Host "Корень: $root"
Write-Host "Compose: $($mode.Mode)"
if ($ComposeProjectName) {
    $env:COMPOSE_PROJECT_NAME = $ComposeProjectName
    Write-Host "COMPOSE_PROJECT_NAME=$ComposeProjectName (изолированный стек — основные volumes не трогаем)"
}

# --- preflight ---
$dockerOk = Test-DockerComposeAvailable
if ($mode.Mode -eq "docker") {
    Add-Check "docker_compose" $dockerOk $(if ($dockerOk) { "docker compose доступен" } else { "docker compose недоступен" })
    if (-not $dockerOk) { throw "Нужен Docker Desktop/Engine с docker compose, либо -ComposeMode wsl" }
} else {
    Add-Check "compose_mode" $true "WSL distro=$($mode.Distro)"
}

# --- detect existing install (migration path) ---
$existing = Test-ExistingRagInstall -RagRoot $root
$report.existing = $existing
if ($existing.exists) {
    Add-Check "existing_install" $true ("env=$($existing.env); containers=$($existing.containers); volumes=$($existing.volumes)")
    if (-not $SkipBackup) {
        Write-Host "Обнаружена прежняя установка — бэкап .env / pg_dump / список коллекций Qdrant (без -v)…"
        try {
            $bak = Backup-ExistingRagInstall -RagRoot $root -ModeInfo $mode -DataRoot $root
            Add-Check "backup" $true $bak
            $report.backup = $bak
            Write-Host "После старта: при смене embedding dim/модели — POST /api/reprocess или -ImportCorpus. Миграции схемы БД не запускаем автоматически."
        } catch {
            Add-Check "backup" $false $_.Exception.Message
            throw "Бэкап не удался: $($_.Exception.Message). Повторите или укажите -SkipBackup явно."
        }
    } else {
        Add-Check "backup" $true "пропущен (-SkipBackup)"
    }
} else {
    Add-Check "existing_install" $true "чистая установка"
}

$cFree = Get-FreeGb "C"
$dFree = Get-FreeGb "D"
Add-Check "disk_C" ($null -eq $cFree -or $cFree -ge 50) "C: свободно ${cFree} ГБ (желательно ≥50)"
Add-Check "disk_D" ($null -eq $dFree -or $dFree -ge 20) "D: свободно ${dFree} ГБ"
$ram = Get-RamGb
Add-Check "ram" ($null -eq $ram -or $ram -ge 12) "RAM ${ram} ГБ"
$gpu = Get-GpuInfo
Add-Check "gpu" ($null -ne $gpu) $(if ($gpu) { ($gpu -join "; ") } else { "nvidia-smi недоступен — LLM/embed могут идти на CPU" })

# Prefer 28080 when 18080 busy (llama-server / other)
$wantPort = if ($UiPort -gt 0) { $UiPort } else {
    $envNow = Read-DotEnv (Join-Path $root ".env")
    if ($envNow["RAG_UI_PORT"]) { [int]$envNow["RAG_UI_PORT"] }
    elseif (Test-TcpPortFree 18080) { 18080 }
    else { 28080 }
}
$portFree = Test-TcpPortFree $wantPort
# Port may already be our nginx — still OK for idempotent reinstall
Add-Check "port_$wantPort" $true $(if ($portFree) { "порт $wantPort свободен" } else { "порт $wantPort занят — если это уже RAG/nginx, install продолжит идемпотентно" })

# --- fastagg / LLM mode ---
$fa = Find-FastaggUrl -Explicit $FastaggUrl
$profiles = Resolve-RagComposeProfileArgs -WithOllama:$WithOllama -Force:$Force -FastaggHit $fa
$report.compose_mode_llm = $profiles.Mode
if ($fa) {
    $modern = Test-FastaggModern $fa.Body
    Add-Check "fastagg" $true "найден $($fa.Url)"
    Add-Check "fastagg_version_fields" ([bool]$modern.Ok) $modern.Reason
    if (-not $modern.Ok) {
        Write-Host "ПРЕДУПРЕЖДЕНИЕ: обновите fast_aggregation (нужны n_ctx/device/placement в health)." -ForegroundColor Yellow
    }
    $report.fastagg = @{
        url = $fa.Url
        modern = [bool]$modern.Ok
        reason = $modern.Reason
        llm = $fa.Body.roles.llm
        embedding = $fa.Body.roles.embedding
    }
} elseif ($profiles.UseOllama) {
    Add-Check "fastagg" $true "не найден — режим Ollama (--profile ollama)"
    $report.fastagg = @{ url = $null; mode = "ollama" }
} else {
    Add-Check "fastagg" $true "не найден — API без LLM (поиск/extractive); подсказка в /api/health"
    Write-Host "ПРЕДУПРЕЖДЕНИЕ: нет fastagg и нет -WithOllama — стек поднимется без генерации." -ForegroundColor Yellow
    $report.fastagg = @{ url = $null; mode = "none" }
}

# --- .env ---
$example = Join-Path $root ".env.example"
$envPath = Join-Path $root ".env"
$hadEnv = Test-Path $envPath
$overrides = @{
    "RAG_UI_PORT" = "$wantPort"
}
if ($fa -and -not $profiles.UseOllama) {
    # Core + fastagg: only FASTAGG_URL (host.docker.internal from контейнера, не 127.0.0.1)
    $faUrl = $fa.Url -replace "127\.0\.0\.1", "host.docker.internal" -replace "localhost", "host.docker.internal"
    $overrides["FASTAGG_URL"] = $faUrl
    $overrides["OLLAMA_HOST"] = ""
    $overrides["EMBEDDING_URL"] = ""
} elseif ($profiles.UseOllama -and -not $fa) {
    $overrides["OLLAMA_HOST"] = "http://ollama:11434"
    $overrides["FASTAGG_URL"] = ""
} elseif ($fa) {
    $faUrl = $fa.Url -replace "127\.0\.0\.1", "host.docker.internal" -replace "localhost", "host.docker.internal"
    $overrides["FASTAGG_URL"] = $faUrl
}
if (-not $hadEnv) {
    $overrides["POSTGRES_PASSWORD"] = New-RandomSecret 20
    $overrides["SESSION_SECRET"] = New-RandomSecret 32
    $overrides["ADMIN_PASSWORD"] = "admin"
    Write-Host "Создаю .env из шаблона (пароли БД сгенерированы локально)."
} else {
    Write-Host "Сохраняю существующий .env, обновляю LLM URL / RAG_UI_PORT при необходимости."
}
Write-DotEnvMerge -ExamplePath $example -TargetPath $envPath -Overrides $overrides
Add-Check "env" $true $(if ($hadEnv) { "merged existing .env" } else { "created .env from example" })

# --- models bootstrap (optional, needs fastagg) ---
if (-not $SkipBootstrap -and $fa) {
    $boot = Join-Path $root "scripts\models\bootstrap.py"
    if (Test-Path $boot) {
        Write-Host "Bootstrap моделей через fastagg (configs/models.yaml)…"
        try {
            & python $boot --fastagg $fa.Url 2>&1 | Tee-Object -Variable bootOut | Out-Null
            Add-Check "bootstrap" ($LASTEXITCODE -eq 0) "exit=$LASTEXITCODE"
            $report.bootstrap_tail = (($bootOut | Select-Object -Last 20) -join "`n")
        } catch {
            Add-Check "bootstrap" $false $_.Exception.Message
        }
    } else {
        Add-Check "bootstrap" $true "скрипт отсутствует — пропуск"
    }
} elseif (-not $fa) {
    Add-Check "bootstrap" $true "пропущен (нет fastagg)"
} else {
    Add-Check "bootstrap" $true "пропущен (-SkipBootstrap)"
}

# --- compose up --build (idempotent, no volume wipe, Ollama only with profile) ---
$composeArgs = @($profiles.Args) + @("up", "-d", "--build")
Write-Host ("docker compose {0} (данные volumes не удаляем, без prune)…" -f ($composeArgs -join " "))
Invoke-RagCompose -RagRoot $root -ModeInfo $mode -ComposeArgs $composeArgs
$ui = "http://127.0.0.1:$wantPort"
$healthUrl = "$ui/api/health"
Write-Host "Ожидание nginx+api healthy (ретраи на 502)…"
$ready = Wait-RagHealthy -UiBase $ui -TimeoutSec 300
Add-Check "api_health" $ready $healthUrl
if (-not $ready) { throw "API не стал ready: $healthUrl" }
try {
    $h = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 10
    Add-Check "llm_backend" $true ("backend=$($h.llm_backend); ollama_profile=$($h.ollama_profile_active)")
    $report.health = $h
} catch {
    Add-Check "llm_backend" $false $_.Exception.Message
}

# capabilities
try {
    $caps = Invoke-RestMethod -Uri "$ui/api/capabilities" -TimeoutSec 30
    $report.capabilities = $caps
    $pol = $caps.policy
    Add-Check "capabilities" $true ("policy=" + ($(if ($pol.policy_version) { $pol.policy_version } else { "ok" })))
} catch {
    Add-Check "capabilities" $false $_.Exception.Message
}

# --- smoke ---
if (-not $SkipSmoke) {
    Write-Host "Smoke: login → upload samples → chat…"
    $envMap = Read-DotEnv $envPath
    $login = $envMap["ADMIN_LOGIN"]; if (-not $login) { $login = "admin" }
    $pass = $envMap["ADMIN_PASSWORD"]; if (-not $pass) { $pass = "admin" }
    $sess = New-Object Microsoft.PowerShell.Commands.WebRequestSession
    try {
        Invoke-RestMethod -Uri "$ui/api/auth/login" -Method POST -Body (@{ login = $login; password = $pass } | ConvertTo-Json) `
            -ContentType "application/json" -WebSession $sess -TimeoutSec 30 | Out-Null
        $sampleDir = Join-Path $root "samples"
        $uploaded = @()
        foreach ($f in @("smoke_invoice.txt", "smoke_policy.txt")) {
            $path = Join-Path $sampleDir $f
            if (-not (Test-Path $path)) { throw "нет sample: $path" }
            $bytes = [System.IO.File]::ReadAllBytes($path)
            $boundary = [guid]::NewGuid().ToString("N")
            $hdr = "--$boundary`r`nContent-Disposition: form-data; name=`"file`"; filename=`"$f`"`r`nContent-Type: text/plain`r`n`r`n"
            $hdrBytes = [System.Text.Encoding]::UTF8.GetBytes($hdr)
            $tail = [System.Text.Encoding]::UTF8.GetBytes("`r`n--$boundary--`r`n")
            $body = New-Object byte[] ($hdrBytes.Length + $bytes.Length + $tail.Length)
            [Array]::Copy($hdrBytes, 0, $body, 0, $hdrBytes.Length)
            [Array]::Copy($bytes, 0, $body, $hdrBytes.Length, $bytes.Length)
            [Array]::Copy($tail, 0, $body, $hdrBytes.Length + $bytes.Length, $tail.Length)
            $resp = Invoke-RestMethod -Uri "$ui/api/documents" -Method POST -WebSession $sess -TimeoutSec 120 `
                -ContentType "multipart/form-data; boundary=$boundary" -Body $body
            $uploaded += $resp
        }
        # Wait ingest jobs + capabilities (host.docker.internal can lag right after recreate)
        $readyDocs = $false
        for ($w = 0; $w -lt 30; $w++) {
            Start-Sleep -Seconds 2
            try {
                $docs = Invoke-RestMethod -Uri "$ui/api/documents?q=smoke_" -WebSession $sess -TimeoutSec 20
                $items = @($docs.documents)
                if (-not $items -and $docs.items) { $items = @($docs.items) }
                if ($items.Count -ge 1) { $readyDocs = $true; break }
            } catch {}
        }
        try { Invoke-RestMethod -Uri "$ui/api/capabilities?refresh=true&probe=true" -TimeoutSec 60 | Out-Null } catch {}
        Start-Sleep -Seconds 3
        $q = "В документе smoke_invoice / счёт №42 какая сумма к оплате (12500)? Цитата из источника."
        $chat = Invoke-RestMethod -Uri "$ui/api/chat" -Method POST -WebSession $sess -TimeoutSec 300 `
            -ContentType "application/json; charset=utf-8" `
            -Body ([System.Text.Encoding]::UTF8.GetBytes((@{ question = $q; retrieval_mode = "lexical" } | ConvertTo-Json -Compress)))
        $ans = [string]$chat.answer
        $cites = @($chat.citations)
        $citeBlob = (($cites | ForEach-Object { "$($_.section) $($_.document_id)" }) -join " ")
        $hasMoney = $ans -match "12500"
        $hasPhrase = $ans -match "локальный контур|без облака"
        $citeSmoke = $citeBlob -match "smoke|invoice|policy|счёт|счет"
        # PASS even if LLM down: lexical extractive must still cite the smoke sample.
        $smokeOk = ($uploaded.Count -ge 2) -and ($cites.Count -gt 0) -and ($hasMoney -or $citeSmoke) -and ($ans.Length -gt 10)
        $report.smoke = @{
            ok = $smokeOk
            answer = $ans
            citations = $cites.Count
            uploaded = $uploaded.Count
            docs_seen = $readyDocs
            cite_smoke = [bool]$citeSmoke
        }
        Add-Check "smoke" $smokeOk $(if ($smokeOk) { "PASS: upload+ответ/цитата по samples" } else { "FAIL: проверьте prefix корпуса, LLM и ingest samples" })
    } catch {
        $report.smoke = @{ ok = $false; error = $_.Exception.Message }
        Add-Check "smoke" $false $_.Exception.Message
    }
}

# --- optional corpus import ---
if ($ImportCorpus) {
    if (-not (Test-Path $ImportCorpus)) { throw "ImportCorpus не найден: $ImportCorpus" }
    Write-Host "Импорт корпуса: скопируйте файлы в inbox и вызовите UI/API import-folder."
    Write-Host "Путь inbox из .env IMPORT_INBOX_HOST. Автокопирование:"
    $envMap = Read-DotEnv $envPath
    $inbox = $envMap["IMPORT_INBOX_HOST"]; if (-not $inbox) { $inbox = "D:\RAG5060\inbox" }
    New-Item -ItemType Directory -Force -Path $inbox | Out-Null
    Copy-Item -Path (Join-Path $ImportCorpus "*") -Destination $inbox -Recurse -Force
    try {
        $sess = New-Object Microsoft.PowerShell.Commands.WebRequestSession
        $login = $envMap["ADMIN_LOGIN"]; if (-not $login) { $login = "admin" }
        $pass = $envMap["ADMIN_PASSWORD"]; if (-not $pass) { $pass = "admin" }
        Invoke-RestMethod -Uri "$ui/api/auth/login" -Method POST -Body (@{ login = $login; password = $pass } | ConvertTo-Json) `
            -ContentType "application/json" -WebSession $sess | Out-Null
        $imp = Invoke-RestMethod -Uri "$ui/api/documents/import-folder" -Method POST -WebSession $sess `
            -ContentType "application/json" -Body (@{ recursive = $true } | ConvertTo-Json)
        Add-Check "import_corpus" $true ("started: " + ($imp | ConvertTo-Json -Compress))
        $report.import = $imp
    } catch {
        Add-Check "import_corpus" $false $_.Exception.Message
    }
}

$fail = @($report.checks | Where-Object { -not $_.ok -and $_.name -in @("docker_compose", "api_health", "smoke") })
$report.ok = ($fail.Count -eq 0)
$report.finished_at = (Get-Date).ToString("o")
$report.ui = $ui
$outJson = Join-Path $root ("artifacts/install-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".json")
New-Item -ItemType Directory -Force -Path (Split-Path $outJson) | Out-Null
($report | ConvertTo-Json -Depth 8) | Set-Content $outJson -Encoding utf8

Write-Host ""
if ($report.ok) {
    Write-Host "PASS: RAG-5060 готов → $ui" -ForegroundColor Green
} else {
    Write-Host "FAIL: смотрите проверки выше и $outJson" -ForegroundColor Red
    exit 1
}
Write-Host "Отчёт: $outJson"

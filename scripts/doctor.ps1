# Сбор диагностики RAG-5060 + fastagg в один zip + краткий отчёт в консоль.
param(
    [string]$RagPath = "",
    [string]$OutDir = "",
    [string]$FastaggUrl = ""
)

. (Join-Path $PSScriptRoot "_rag5060-common.ps1")
$root = Get-RagRoot -Hint $RagPath
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$work = if ($OutDir) { Join-Path $OutDir "rag5060-doctor-$stamp" } else { Join-Path $root "artifacts\doctor-$stamp" }
New-Item -ItemType Directory -Force -Path $work | Out-Null

function Save-Text($Name, $Content) {
    $path = Join-Path $work $Name
    if ($null -eq $Content) { $Content = "" }
    if ($Content -is [string]) {
        Set-Content -Path $path -Value $Content -Encoding utf8
    } else {
        ($Content | ConvertTo-Json -Depth 10) | Set-Content -Path $path -Encoding utf8
    }
}

$meta = [ordered]@{
    collected_at = (Get-Date).ToString("o")
    rag_root = $root
    computer = $env:COMPUTERNAME
    user = $env:USERNAME
}
Save-Text "meta.json" $meta

try { Save-Text "docker-version.txt" ((& docker version 2>&1 | Out-String)) } catch { Save-Text "docker-version.txt" $_ }
try { Save-Text "compose-version.txt" ((& docker compose version 2>&1 | Out-String)) } catch {}
try { Save-Text "docker-ps.txt" ((& docker ps -a 2>&1 | Out-String)) } catch {}

$fa = Find-FastaggUrl -Explicit $FastaggUrl
$modern = $null
if ($fa) {
    Save-Text "fastagg-health.json" $fa.Body
    Save-Text "fastagg-url.txt" $fa.Url
    $modern = Test-FastaggModern $fa.Body
    Save-Text "fastagg-modern.json" $modern
} else {
    Save-Text "fastagg-url.txt" "NOT_FOUND"
}

$ui = Get-UiBase -RagRoot $root
Save-Text "ui-base.txt" $ui
$h = $null; $c = $null
try {
    $h = Invoke-RestMethod -Uri "$ui/api/health" -TimeoutSec 15
    Save-Text "rag-health.json" $h
} catch { Save-Text "rag-health-error.txt" $_.Exception.Message }
try {
    $c = Invoke-RestMethod -Uri "$ui/api/capabilities" -TimeoutSec 30
    Save-Text "rag-capabilities.json" $c
} catch {
    try {
        $c2 = Invoke-RestMethod -Uri "$ui/api/admin/system" -TimeoutSec 30
        Save-Text "rag-admin-system.json" $c2
    } catch { Save-Text "rag-capabilities-error.txt" $_.Exception.Message }
}

foreach ($name in @("rag5060-api-1", "rag5060-nginx-1", "rag5060-postgres-1", "rag5060-qdrant-1", "rag5060-valkey-1", "rag5060-ollama-1")) {
    try {
        $logs = & docker logs --tail 200 $name 2>&1 | Out-String
        Save-Text "logs-$name.txt" $logs
    } catch {}
}

try { Save-Text "nvidia-smi.txt" ((& nvidia-smi 2>&1 | Out-String)) } catch { Save-Text "nvidia-smi.txt" "unavailable" }
$vram = $null
try {
    $vram = (& nvidia-smi --query-gpu=memory.free,memory.total --format=csv,noheader 2>$null | Select-Object -First 1)
} catch {}
Save-Text "disk.txt" ("C free GB=$(Get-FreeGb C); D free GB=$(Get-FreeGb D); RAM GB=$(Get-RamGb); VRAM=$vram")

Push-Location $root
try {
    $gitHash = (git rev-parse HEAD 2>&1 | Out-String).Trim()
    $gitTxt = @(
        $gitHash
        (git status -sb 2>&1 | Out-String).Trim()
        (git log -5 --oneline 2>&1 | Out-String).Trim()
    ) -join "`n"
} finally { Pop-Location }
Save-Text "git.txt" $gitTxt

$envMap = Read-DotEnv (Join-Path $root ".env")
$redacted = @{}
foreach ($k in $envMap.Keys) {
    if ($k -match "PASSWORD|SECRET|TOKEN|KEY") { $redacted[$k] = "***" } else { $redacted[$k] = $envMap[$k] }
}
Save-Text "env-redacted.json" $redacted

# Doc/chunk counts (best-effort via API)
$docsN = $null; $chunksN = $null
try {
    $sess = New-Object Microsoft.PowerShell.Commands.WebRequestSession
    $login = if ($envMap["ADMIN_LOGIN"]) { $envMap["ADMIN_LOGIN"] } else { "admin" }
    $pass = if ($envMap["ADMIN_PASSWORD"]) { $envMap["ADMIN_PASSWORD"] } else { "admin" }
    Invoke-RestMethod -Uri "$ui/api/auth/login" -Method POST -Body (@{ login = $login; password = $pass } | ConvertTo-Json) `
        -ContentType "application/json" -WebSession $sess -TimeoutSec 20 | Out-Null
    $st = Invoke-RestMethod -Uri "$ui/api/admin/storage" -WebSession $sess -TimeoutSec 30
    Save-Text "storage.json" $st
    $docsN = $st.documents
    $chunksN = $st.chunks
} catch {
    Save-Text "storage-error.txt" $_.Exception.Message
}

$mode = if ($h -and $h.ollama_profile_active) { "ollama" } else { "core" }
$summary = [ordered]@{
    rag_git = $gitHash
    fastagg_url = $(if ($fa) { $fa.Url } else { $null })
    fastagg_modern = $(if ($modern) { [bool]$modern.Ok } else { $false })
    fastagg_modern_reason = $(if ($modern) { $modern.Reason } else { "fastagg not found" })
    mode = $mode
    llm_backend = $(if ($h) { $h.llm_backend } else { $null })
    llm = $(if ($c) { $c.roles.llm } else { $null })
    embedding = $(if ($c) { $c.roles.embedding } else { $null })
    reranker = $(if ($c) { $c.roles.reranker } else { $null })
    index = $(if ($c) { $c.index } else { $null })
    documents = $docsN
    chunks = $chunksN
    vram_free = "$vram"
}
Save-Text "summary.json" $summary

Write-Host ""
Write-Host "=== RAG-5060 doctor ===" -ForegroundColor Cyan
Write-Host ("RAG git:        {0}" -f $gitHash)
Write-Host ("Mode:           {0} (llm_backend={1})" -f $mode, $(if ($h) { $h.llm_backend } else { "?" }))
Write-Host ("fastagg:        {0}" -f $(if ($fa) { $fa.Url } else { "NOT_FOUND" }))
Write-Host ("fastagg modern: {0}" -f $(if ($modern) { "$($modern.Ok) — $($modern.Reason)" } else { "n/a (need ≥ f59bdf7)" }))
if ($c) {
    Write-Host ("LLM:            avail={0} model={1} node/placement={2}" -f $c.roles.llm.available, $c.roles.llm.model_ref, $c.roles.llm.node)
    Write-Host ("Embedding:      avail={0} dim={1} model={2} node={3}" -f $c.roles.embedding.available, $c.roles.embedding.dim, $c.roles.embedding.model_ref, $c.roles.embedding.node)
    Write-Host ("Reranker:       avail={0} model={1} node={2}" -f $c.roles.reranker.available, $c.roles.reranker.model_ref, $c.roles.reranker.node)
    Write-Host ("Index:          {0} {1}" -f $c.index.state, $(if ($c.index.hint) { $c.index.hint } else { "" }))
}
Write-Host ("Corpus:         docs={0} chunks={1}" -f $docsN, $chunksN)
Write-Host ("VRAM free:      {0}" -f $vram)

$zip = "$work.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path (Join-Path $work "*") -DestinationPath $zip -Force
Write-Host "Диагностика: $zip" -ForegroundColor Green
Write-Host $zip

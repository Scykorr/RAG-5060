# Сбор диагностики RAG-5060 + fastagg в один zip.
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
if ($fa) {
    Save-Text "fastagg-health.json" $fa.Body
    Save-Text "fastagg-url.txt" $fa.Url
    $mod = Test-FastaggModern $fa.Body
    Save-Text "fastagg-modern.json" $mod
} else {
    Save-Text "fastagg-url.txt" "NOT_FOUND"
}

$ui = Get-UiBase -RagRoot $root
Save-Text "ui-base.txt" $ui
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

foreach ($name in @("rag5060-api-1", "rag5060-nginx-1", "rag5060-postgres-1", "rag5060-qdrant-1", "rag5060-valkey-1")) {
    try {
        $logs = & docker logs --tail 200 $name 2>&1 | Out-String
        Save-Text "logs-$name.txt" $logs
    } catch {}
}

try { Save-Text "nvidia-smi.txt" ((& nvidia-smi 2>&1 | Out-String)) } catch { Save-Text "nvidia-smi.txt" "unavailable" }
Save-Text "disk.txt" ("C free GB=$(Get-FreeGb C); D free GB=$(Get-FreeGb D); RAM GB=$(Get-RamGb)")
Push-Location $root
try {
    $gitTxt = @(
        (git rev-parse HEAD 2>&1 | Out-String).Trim()
        (git status -sb 2>&1 | Out-String).Trim()
        (git log -5 --oneline 2>&1 | Out-String).Trim()
    ) -join "`n"
} finally { Pop-Location }
Save-Text "git.txt" $gitTxt

# .env keys only (no secrets)
$envMap = Read-DotEnv (Join-Path $root ".env")
$redacted = @{}
foreach ($k in $envMap.Keys) {
    if ($k -match "PASSWORD|SECRET|TOKEN|KEY") { $redacted[$k] = "***" } else { $redacted[$k] = $envMap[$k] }
}
Save-Text "env-redacted.json" $redacted

$zip = "$work.zip"
if (Test-Path $zip) { Remove-Item $zip -Force }
Compress-Archive -Path (Join-Path $work "*") -DestinationPath $zip -Force
Write-Host "Диагностика: $zip" -ForegroundColor Green
Write-Host $zip

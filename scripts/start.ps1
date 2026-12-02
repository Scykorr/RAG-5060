# Быстрый старт уже установленного RAG-5060 (без wipe).
# По умолчанию: core без контейнера Ollama. LLM — через fastagg.
param(
    [string]$RagPath = "",
    [ValidateSet("", "docker", "wsl")]
    [string]$ComposeMode = "",
    [string]$Distro = "Ubuntu-24.04",
    [string]$FastaggUrl = "",
    [switch]$WithOllama,
    [switch]$Force,
    [int]$TimeoutSec = 180
)

. (Join-Path $PSScriptRoot "_rag5060-common.ps1")
$root = Get-RagRoot -Hint $RagPath
$mode = Resolve-ComposeMode -ComposeMode $ComposeMode -Distro $Distro

Write-Host "Ожидание fastagg (до ${TimeoutSec}s)…"
$deadline = (Get-Date).AddSeconds([Math]::Min(60, $TimeoutSec))
$fa = $null
while ((Get-Date) -lt $deadline) {
    $fa = Find-FastaggUrl -Explicit $FastaggUrl
    if ($fa) { break }
    Start-Sleep -Seconds 2
}
if (-not $fa) {
    $fa = Find-FastaggUrl -Explicit $FastaggUrl
}
$profiles = Resolve-RagComposeProfileArgs -WithOllama:$WithOllama -Force:$Force -FastaggHit $fa
if ($profiles.Fastagg) {
    Write-Host "fastagg: $($profiles.Fastagg.Url)"
} elseif ($profiles.UseOllama) {
    Write-Host "Режим Ollama (--profile ollama), fastagg не найден."
} else {
    Write-Host "ПРЕДУПРЕЖДЕНИЕ: fastagg не отвечает за отведённое время — degraded-режим (поиск/extractive без генерации). Ollama не поднимаем. Запустите fastagg или повторите с -WithOllama." -ForegroundColor Yellow
}

$composeArgs = @($profiles.Args) + @("up", "-d")
Write-Host "compose mode=$($profiles.Mode) args=$($composeArgs -join ' ')"
Invoke-RagCompose -RagRoot $root -ModeInfo $mode -ComposeArgs $composeArgs
$ui = Get-UiBase -RagRoot $root
$ok = Wait-HttpOk -Url "$ui/api/health" -TimeoutSec $TimeoutSec
if (-not $ok) {
    Write-Error "RAG не ответил: $ui/api/health"
    exit 1
}
Write-Host "RAG отвечает: $ui" -ForegroundColor Green
try {
    $h = Invoke-RestMethod -Uri "$ui/api/health" -TimeoutSec 10
    Write-Host ("llm_backend={0} ready={1} status={2}" -f $h.llm_backend, $h.ready, $h.status)
    if ($h.hints) { $h.hints | ForEach-Object { Write-Host "hint: $_" -ForegroundColor Yellow } }
} catch {}

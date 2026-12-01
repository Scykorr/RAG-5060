# Быстрый старт уже установленного RAG-5060 (без wipe).
param(
    [string]$RagPath = "",
    [ValidateSet("", "docker", "wsl")]
    [string]$ComposeMode = "",
    [string]$Distro = "Ubuntu-24.04",
    [string]$FastaggUrl = "",
    [int]$TimeoutSec = 180
)

. (Join-Path $PSScriptRoot "_rag5060-common.ps1")
$root = Get-RagRoot -Hint $RagPath
$mode = Resolve-ComposeMode -ComposeMode $ComposeMode -Distro $Distro

$fa = Find-FastaggUrl -Explicit $FastaggUrl
if ($fa) {
    Write-Host "fastagg: $($fa.Url)"
} else {
    Write-Host "ПРЕДУПРЕЖДЕНИЕ: fastagg не отвечает — чат может быть без LLM/embedding." -ForegroundColor Yellow
}

Invoke-RagCompose -RagRoot $root -ModeInfo $mode -ComposeArgs @("--profile", "core", "up", "-d")
$ui = Get-UiBase -RagRoot $root
$ok = Wait-HttpOk -Url "$ui/api/health" -TimeoutSec $TimeoutSec
if (-not $ok) {
    Write-Error "RAG не ответил: $ui/api/health"
    exit 1
}
Write-Host "RAG отвечает: $ui" -ForegroundColor Green

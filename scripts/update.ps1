# Обновление RAG-5060: git pull + rebuild + smoke. Volumes/данные не трогаем.
param(
    [string]$RagPath = "",
    [ValidateSet("", "docker", "wsl")]
    [string]$ComposeMode = "",
    [string]$Distro = "Ubuntu-24.04",
    [string]$FastaggUrl = "",
    [switch]$WithOllama,
    [switch]$Force,
    [switch]$SkipGitPull,
    [switch]$SkipSmoke,
    [switch]$RunMigrations
)

. (Join-Path $PSScriptRoot "_rag5060-common.ps1")
$root = Get-RagRoot -Hint $RagPath
$mode = Resolve-ComposeMode -ComposeMode $ComposeMode -Distro $Distro

Write-Host "=== RAG-5060 update ===" -ForegroundColor Cyan
Write-Host "Данные volumes сохраняются. Wipe/удаление коллекций НЕ выполняется."

if (-not $SkipGitPull) {
    Push-Location $root
    try {
        git pull --ff-only
        if ($LASTEXITCODE -ne 0) { throw "git pull --ff-only не удался (есть локальные коммиты/конфликт?)" }
    } finally { Pop-Location }
} else {
    Write-Host "git pull пропущен"
}

if ($RunMigrations) {
    Write-Host "Миграции: в этом репозитории схема поднимается через init_db при старте API."
    Write-Host "Отдельный migrate-runner не вызывается. Если нужны ручные SQL — согласуйте отдельно."
}

$fa = Find-FastaggUrl -Explicit $FastaggUrl
$profiles = Resolve-RagComposeProfileArgs -WithOllama:$WithOllama -Force:$Force -FastaggHit $fa
$composeArgs = @($profiles.Args) + @("up", "-d", "--build")
Invoke-RagCompose -RagRoot $root -ModeInfo $mode -ComposeArgs $composeArgs
$ui = Get-UiBase -RagRoot $root
if (-not (Wait-HttpOk -Url "$ui/api/health" -TimeoutSec 240)) {
    throw "API не ready после update: $ui/api/health"
}

if (-not $SkipSmoke) {
    & (Join-Path $PSScriptRoot "install.ps1") -RagPath $root -ComposeMode $mode.Mode -Distro $mode.Distro `
        -FastaggUrl $FastaggUrl -WithOllama:$WithOllama -Force:$Force -SkipBootstrap -SkipSmoke:$false
} else {
    Write-Host "OK: стек обновлён → $ui (llm mode=$($profiles.Mode))"
}

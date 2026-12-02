# Локальный прогон L1j в D:\RAG5060-test (отдельный project/port). Не трогает живой стек.
param(
    [string]$TestRoot = "D:\RAG5060-test",
    [int]$UiPort = 28081,
    [string]$ComposeProjectName = "rag5060test",
    [string]$SetupExe = "",
    [switch]$SkipBuild,
    [switch]$SkipStack
)
$ErrorActionPreference = "Stop"
$repo = Split-Path (Split-Path $PSScriptRoot)
Set-Location $repo
$runId = Get-Date -Format "yyyyMMdd-HHmmss"
$art = Join-Path $repo "artifacts\$runId-l1j"
New-Item -ItemType Directory -Force -Path $art | Out-Null
$report = Join-Path $art "REPORT.md"
$lines = @("# L1j local test $runId", "", "Root: `$TestRoot` port=$UiPort project=$ComposeProjectName", "")

function Add-R([string]$s) { $script:lines += $s; Write-Host $s }

# 1) Build Setup if needed
if (-not $SetupExe) {
    if (-not $SkipBuild) {
        Add-R "## Build Setup.exe"
        try {
            $built = & pwsh -NoProfile -ExecutionPolicy Bypass -File (Join-Path $repo "packaging\build-installer.ps1")
            $SetupExe = ($built | Select-Object -Last 1)
            Add-R "- PASS build → $SetupExe"
        } catch {
            Add-R "- FAIL build: $($_.Exception.Message)"
            Add-R "- Hint: install Inno Setup 6 or download CI artifact"
            ($lines -join "`n") | Set-Content $report -Encoding utf8
            throw
        }
    } else {
        $SetupExe = Get-ChildItem (Join-Path $repo "dist\installer") -Filter "RAG5060-Setup-*.exe" |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName
    }
}
if (-not $SetupExe -or -not (Test-Path $SetupExe)) { throw "No Setup.exe" }
Copy-Item $SetupExe $art -Force
Copy-Item (Join-Path (Split-Path $SetupExe) "SHA256SUMS.txt") $art -Force -ErrorAction SilentlyContinue
Copy-Item (Join-Path (Split-Path $SetupExe) "release.json") $art -Force -ErrorAction SilentlyContinue

# 2) Clean install
Add-R "## Clean install"
if (Test-Path $TestRoot) {
    Add-R "- WARN: $TestRoot exists — will reuse/overwrite app\ only via Setup"
}
$env:RAG5060_SKIP_STACK = $(if ($SkipStack) { "1" } else { $null })
$p = Start-Process -FilePath $SetupExe -ArgumentList @(
    "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
    "/DIR=$TestRoot",
    "/TASKS=desktopicon"
) -Wait -PassThru
Add-R "- Setup exit=$($p.ExitCode)"
# Force project/port after layout if SkipStack then run install-from-setup ourselves
$app = Join-Path $TestRoot "app"
if ($SkipStack -or $p.ExitCode -notin @(0, 3010)) {
    Add-R "- Running install-from-setup with custom port/project…"
    & pwsh -NoProfile -ExecutionPolicy Bypass -File (Join-Path $app "packaging\install-from-setup.ps1") `
        -InstallRoot $TestRoot -DataRoot $TestRoot -UiPort $UiPort -ComposeProjectName $ComposeProjectName `
        -Silent -SkipPrereqGui -SkipSmoke:($SkipStack) $(if ($SkipStack) { "-SkipStack" } else { $null })
}

$checks = @()
foreach ($f in @(
        "$TestRoot\app\docker-compose.yml",
        "$TestRoot\app\scripts\windows\Open-Rag.ps1",
        "$TestRoot\config\rag.env"
    )) {
    $ok = Test-Path $f
    $checks += @{ path = $f; ok = $ok }
    Add-R ("- {0} {1}" -f $(if ($ok) { "PASS" } else { "FAIL" }), $f)
}

if (-not $SkipStack) {
    Add-R "## Health / smoke"
    $ok = $false
    $deadline = (Get-Date).AddMinutes(4)
    while ((Get-Date) -lt $deadline) {
        try {
            $h = Invoke-RestMethod "http://127.0.0.1:$UiPort/api/health" -TimeoutSec 5
            if ($h) { $ok = $true; Add-R "- PASS health version=$($h.version)"; break }
        } catch { Start-Sleep 3 }
    }
    if (-not $ok) { Add-R "- FAIL health" }
}

Add-R "## Manual remaining"
Add-R "- Upgrade 0.2.0 → 0.3.0-dev via UI button: run after two Setup builds"
Add-R "- Broken upgrade rollback: point LocalSetup at corrupt exe"
Add-R "- Uninstall: data\ must remain"
Add-R ""
Add-R "Artifacts: $art"

($lines -join "`n") | Set-Content $report -Encoding utf8
Write-Host "REPORT $report"

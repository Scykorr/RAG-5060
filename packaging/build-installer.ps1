# Build RAG5060-Setup-<version>.exe (local or CI). Requires Inno Setup 6 (ISCC).
param(
    [string]$RepoRoot = "",
    [string]$Version = "",
    [string]$RunNumber = "0"
)
$ErrorActionPreference = "Stop"
if (-not $RepoRoot) { $RepoRoot = Split-Path -Parent $PSScriptRoot }
Set-Location $RepoRoot

if (-not $Version) {
    $Version = (Get-Content (Join-Path $RepoRoot "VERSION") -Raw).Trim()
}
$fileVer = $Version
if ($RunNumber -and $RunNumber -ne "0") {
    $fileVer = "$Version+$RunNumber"
}
$quad = ($Version -split "[^0-9]" | Where-Object { $_ -ne "" })
while ($quad.Count -lt 4) { $quad += "0" }
$quadStr = ($quad[0..3] -join ".")

Write-Host "Version=$Version file=$fileVer quad=$quadStr"

& (Join-Path $PSScriptRoot "stage-app.ps1") -RepoRoot $RepoRoot

$isccCandidates = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles}\Inno Setup 6\ISCC.exe",
    "C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"),
    (Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 7\ISCC.exe")
)
$iscc = $isccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) {
    Write-Host "Inno Setup not found — trying choco install innosetup…"
    choco install innosetup -y
    $iscc = $isccCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
}
if (-not $iscc) { throw "ISCC.exe not found after choco install" }

$outName = "RAG5060-Setup-$Version"
$args = @(
    "/DMyAppVersion=$Version",
    "/DMyAppVersionFull=$fileVer",
    "/DMyAppVersionQuad=$quadStr",
    "/DSetupBaseName=$outName",
    (Join-Path $PSScriptRoot "rag5060.iss")
)
Write-Host "ISCC $($args -join ' ')"
& $iscc @args
if ($LASTEXITCODE -ne 0) { throw "ISCC failed: $LASTEXITCODE" }

$dist = Join-Path $RepoRoot "dist\installer"
$exe = Get-ChildItem $dist -Filter "RAG5060-Setup-*.exe" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
if (-not $exe) { throw "Setup exe not found in $dist" }

$sumPath = Join-Path $dist "SHA256SUMS.txt"
$hash = (Get-FileHash -Algorithm SHA256 $exe.FullName).Hash.ToLower()
Set-Content -Path $sumPath -Value ("{0}  {1}" -f $hash, $exe.Name) -Encoding ascii

# release.json for updater / UI
$relSrc = Join-Path $RepoRoot "packaging\release.json"
$relOut = Join-Path $dist "release.json"
if (Test-Path $relSrc) {
    $rel = Get-Content $relSrc -Raw | ConvertFrom-Json
    $rel.version = $Version
    if (-not $rel.images) { $rel | Add-Member -NotePropertyName images -NotePropertyValue (@{}) }
    $rel.images.api = "ghcr.io/scykorr/rag-5060-api:$Version"
    ($rel | ConvertTo-Json -Depth 6) | Set-Content $relOut -Encoding utf8
} else {
    @{
        schema_version   = 1
        product          = "RAG5060"
        version          = $Version
        min_upgrade_from = "0.2.0"
        migrations       = $false
        reprocess        = $false
        images           = @{ api = "ghcr.io/scykorr/rag-5060-api:$Version" }
    } | ConvertTo-Json -Depth 6 | Set-Content $relOut -Encoding utf8
}

Write-Host "Built $($exe.FullName)"
Write-Host "SHA256 $hash"
Write-Host "release.json → $relOut"
Write-Output $exe.FullName

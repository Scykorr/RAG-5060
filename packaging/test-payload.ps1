# Compare staged tree top-level (+ known roots) against payload-allowlist.txt. Exit 1 on extras.
param(
    [string]$StageDir = "",
    [string]$Allowlist = ""
)
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
if (-not $StageDir) { $StageDir = Join-Path (Split-Path $here) "dist\stage\app" }
if (-not $Allowlist) { $Allowlist = Join-Path $here "payload-allowlist.txt" }
if (-not (Test-Path $StageDir)) { throw "StageDir missing: $StageDir" }
if (-not (Test-Path $Allowlist)) { throw "Allowlist missing: $Allowlist" }

$allowed = Get-Content $Allowlist |
    ForEach-Object { $_.Trim() } |
    Where-Object { $_ -and -not $_.StartsWith("#") }

function Normalize([string]$p) {
    return ($p -replace "/", "\").TrimEnd("\").ToLowerInvariant()
}

$allowedNorm = @{}
foreach ($a in $allowed) {
    $allowedNorm[(Normalize $a)] = $true
}

# Every top-level entry must be allowlisted (dir with trailing concept or file)
$extras = @()
Get-ChildItem $StageDir -Force | ForEach-Object {
    $rel = $_.Name
    if ($_.PSIsContainer) { $key = Normalize ($rel + "\") ; $key2 = Normalize $rel }
    else { $key = Normalize $rel ; $key2 = $key }
    if (-not ($allowedNorm.ContainsKey($key) -or $allowedNorm.ContainsKey($key2))) {
        $extras += $rel
    }
}

# Forbidden nested roots anywhere
$forbidden = @("tests", "fixtures", "samples", "artifacts", ".cursor", "Обучение", "data", ".git")
$forbiddenHits = @()
Get-ChildItem $StageDir -Recurse -Directory -Force -ErrorAction SilentlyContinue | ForEach-Object {
    $name = $_.Name
    if ($forbidden -contains $name) {
        $rel = $_.FullName.Substring($StageDir.Length).TrimStart("\")
        # allow apps/**/fixtures if any? user said fixtures/ out — flag all
        $forbiddenHits += $rel
    }
}

if ($extras.Count -or $forbiddenHits.Count) {
    Write-Host "PAYLOAD ALLOWLIST FAIL"
    if ($extras.Count) {
        Write-Host "Top-level extras:"
        $extras | ForEach-Object { Write-Host "  + $_" }
    }
    if ($forbiddenHits.Count) {
        Write-Host "Forbidden nested dirs:"
        $forbiddenHits | Select-Object -First 40 | ForEach-Object { Write-Host "  ! $_" }
    }
    exit 1
}

Write-Host "PAYLOAD ALLOWLIST OK ($($allowed.Count) rules) stage=$StageDir"
$files = Get-ChildItem $StageDir -Recurse -File | Measure-Object
Write-Host "files=$($files.Count)"
exit 0

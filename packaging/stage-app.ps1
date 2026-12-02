# Stage app payload for Inno Setup (no .git / artifacts / heavy caches).
param(
    [string]$RepoRoot = "",
    [string]$OutDir = ""
)
$ErrorActionPreference = "Stop"
if (-not $RepoRoot) { $RepoRoot = Split-Path -Parent $PSScriptRoot }
if (-not $OutDir) { $OutDir = Join-Path $RepoRoot "dist\stage\app" }

if (Test-Path $OutDir) { Remove-Item $OutDir -Recurse -Force }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null

$excludeDirs = @(
    ".git", ".venv", "artifacts", "node_modules", "__pycache__",
    "dist", "build", ".pytest_cache", "vendor\python-wheels"
)
# robocopy: copy essentials
$xd = @()
foreach ($d in $excludeDirs) { $xd += @("/XD", $d) }

& robocopy $RepoRoot $OutDir /E /NFL /NDL /NJH /NJS /nc /ns /np @xd `
    /XF "*.pyc" "*.pyo" ".env" "*.vhdx" "*.gguf" | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed: $LASTEXITCODE" }

# Ensure VERSION present
Copy-Item (Join-Path $RepoRoot "VERSION") (Join-Path $OutDir "VERSION") -Force
Copy-Item (Join-Path $RepoRoot "CHANGELOG.md") (Join-Path $OutDir "CHANGELOG.md") -Force -ErrorAction SilentlyContinue

# Minimal .env.example only (secrets generated at install)
Write-Host "Staged: $OutDir"
(Get-ChildItem $OutDir | Measure-Object).Count

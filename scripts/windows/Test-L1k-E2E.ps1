# Real E2E for L1k (no SkipStack). Evidence → artifacts\<run-id>-l1k\
param(
    [string]$TestRoot = "D:\RAG5060-test",
    [int]$UiPort = 28081,
    [string]$ComposeProjectName = "rag5060test",
    [string]$SetupExe = "",
    [switch]$SkipUpgrade
)
$ErrorActionPreference = "Continue"
$repo = Split-Path (Split-Path $PSScriptRoot)
Set-Location $repo
$runId = Get-Date -Format "yyyyMMdd-HHmmss"
$art = Join-Path $repo "artifacts\$runId-l1k"
New-Item -ItemType Directory -Force -Path $art | Out-Null

function Ev([string]$name, [string]$text) {
    Set-Content (Join-Path $art $name) $text -Encoding utf8
    Write-Host $text
}

# --- docker before ---
$before = docker ps --format "{{.Names}}`t{{.Status}}`t{{.Ports}}" 2>&1 | Out-String
Ev "docker-ps-before.txt" $before
if ($before -notmatch "rag5060-nginx") { Write-Warning "live rag5060 stack not seen — continue anyway" }

# --- build slim setup ---
Remove-Item Env:RAG5060_SKIP_STACK -ErrorAction SilentlyContinue
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $repo "packaging\build-installer.ps1") -Version "0.3.0-dev" -RunNumber "l1k"
$SetupExe = Get-ChildItem (Join-Path $repo "dist\installer") -Filter "RAG5060-Setup-*.exe" |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName
Copy-Item $SetupExe $art -Force
Copy-Item (Join-Path $repo "dist\installer\SHA256SUMS.txt") $art -Force
Copy-Item (Join-Path $repo "dist\installer\release.json") $art -Force
$top = Get-ChildItem (Join-Path $repo "dist\stage\app") -Name | Out-String
Ev "payload-top.txt" $top
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $repo "packaging\test-payload.ps1") `
    -StageDir (Join-Path $repo "dist\stage\app") | Tee-Object -FilePath (Join-Path $art "payload-allowlist.txt")

# stop leftover test containers only
docker ps -a --filter "name=rag5060test" --format "{{.Names}}" | ForEach-Object { docker rm -f $_ 2>$null }

$log = Join-Path $art "setup-e2e.log"
$args = @(
    "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
    "/DIR=$TestRoot",
    "/UIPORT=$UiPort",
    "/COMPOSEPROJECT=$ComposeProjectName",
    "/TASKS=!autostart,!firewalllan",
    "/LOG=$log"
)
Ev "setup-args.txt" ($args -join " ")
$p = Start-Process -FilePath $SetupExe -ArgumentList $args -Wait -PassThru
Ev "setup-exit.txt" "exit=$($p.ExitCode)"

# evidence: env + registry
$ragEnv = Get-Content (Join-Path $TestRoot "config\rag.env") -Raw -ErrorAction SilentlyContinue
Ev "rag.env.txt" $ragEnv
$reg = Get-ItemProperty HKLM:\Software\RAG5060 -ErrorAction SilentlyContinue | ConvertTo-Json
Ev "registry.json" $reg

$after = docker ps --format "{{.Names}}`t{{.Status}}`t{{.Ports}}" 2>&1 | Out-String
Ev "docker-ps-after.txt" $after

# live stack must still be present
$liveOk = $after -match "rag5060-nginx"
$testOk = $after -match "rag5060test"
Ev "isolation.txt" "live_rag5060_present=$liveOk test_project_present=$testOk"

# health
$health = ""
try { $health = Invoke-RestMethod "http://127.0.0.1:$UiPort/api/health" -TimeoutSec 15 | ConvertTo-Json -Depth 6 } catch { $health = "$_" }
Ev "health.json" $health

# inbox 2 files
$inbox = Join-Path $TestRoot "inbox"
$smoke = Join-Path $TestRoot "app\smoke"
Copy-Item (Join-Path $smoke "sample-invoice.txt") $inbox -Force -ErrorAction SilentlyContinue
Copy-Item (Join-Path $smoke "sample-note.txt") $inbox -Force -ErrorAction SilentlyContinue
Start-Sleep 25
$proc = Get-ChildItem (Join-Path $inbox "processed") -ErrorAction SilentlyContinue | Select-Object Name,Length
$failed = Get-ChildItem (Join-Path $inbox "failed") -ErrorAction SilentlyContinue | Select-Object Name
Ev "inbox-processed.txt" (($proc | Format-Table | Out-String) + "`nfailed=`n" + ($failed | Format-Table | Out-String))

# search/chat
$adminPass = (($ragEnv -split "`n") | Where-Object { $_ -match '^ADMIN_PASSWORD=(.+)$' } | ForEach-Object { $Matches[1].Trim() } | Select-Object -First 1)
$sess = New-Object Microsoft.PowerShell.Commands.WebRequestSession
try {
    Invoke-RestMethod -Uri "http://127.0.0.1:$UiPort/api/auth/login" -Method POST -ContentType "application/json" `
        -Body (@{ login = "admin"; password = $adminPass } | ConvertTo-Json) -WebSession $sess | Out-Null
    $chat = Invoke-RestMethod -Uri "http://127.0.0.1:$UiPort/api/chat" -Method POST -ContentType "application/json" -WebSession $sess `
        -Body (@{ question = "rag5060-smoke-token-alpha"; session_id = $null } | ConvertTo-Json)
    Ev "smoke-chat.json" ($chat | ConvertTo-Json -Depth 8)
} catch {
    Ev "smoke-chat.json" "ERROR $_"
}

# open UI (browser)
try { Start-Process "http://127.0.0.1:$UiPort/" } catch {}

Write-Host "E2E artifacts: $art"
Write-Output $art

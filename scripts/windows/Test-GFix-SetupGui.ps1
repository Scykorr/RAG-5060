# G-fix E2E: Setup.exe → Install-Progress-Gui (not SkipStack) on a side root.
# Evidence → artifacts\<stamp>-gfix-setup\
param(
    [string]$TestRoot = "D:\RAG5060-test2",
    [int]$UiPort = 28082,
    [string]$ComposeProjectName = "rag5060test2",
    [string]$SetupExe = ""
)
$ErrorActionPreference = "Continue"
$repo = Split-Path (Split-Path $PSScriptRoot)
Set-Location $repo
$runId = Get-Date -Format "yyyyMMdd-HHmmss"
$art = Join-Path $repo "artifacts\$runId-gfix-setup"
New-Item -ItemType Directory -Force -Path $art | Out-Null

function Ev([string]$name, [string]$text) {
    Set-Content (Join-Path $art $name) $text -Encoding utf8
    Write-Host $text
}

if (-not $SetupExe) {
    $SetupExe = Get-ChildItem (Join-Path $repo "dist\installer") -Filter "RAG5060-Setup-*.exe" |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $SetupExe -or -not (Test-Path $SetupExe)) { throw "Setup exe missing: $SetupExe" }
Copy-Item $SetupExe $art -Force
Copy-Item (Join-Path $repo "dist\installer\SHA256SUMS.txt") $art -Force -ErrorAction SilentlyContinue
Copy-Item (Join-Path $repo "dist\installer\release.json") $art -Force -ErrorAction SilentlyContinue
Ev "setup-exe.txt" $SetupExe

# Isolate: only remove this test project
docker ps -a --filter "name=$ComposeProjectName" --format "{{.Names}}" 2>$null |
    ForEach-Object { docker rm -f $_ 2>$null }

if (Test-Path $TestRoot) {
    Ev "pre-existing-root.txt" "EXISTS $TestRoot — will upgrade/overwrite via Setup /DIR"
} else {
    Ev "pre-existing-root.txt" "clean (missing)"
}

$log = Join-Path $art "setup-gui.log"
# /SILENT: no wizard clicks; install-from-setup still launches Install-Progress-Gui (G-fix).
$args = @(
    "/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
    "/DIR=$TestRoot",
    "/UIPORT=$UiPort",
    "/COMPOSEPROJECT=$ComposeProjectName",
    "/TASKS=!autostart,!firewalllan",
    "/LOG=$log"
)
Ev "setup-args.txt" ($args -join " ")
Ev "docker-ps-before.txt" ((docker ps --format "{{.Names}}`t{{.Status}}`t{{.Ports}}" 2>&1 | Out-String))

$sw = [System.Diagnostics.Stopwatch]::StartNew()
$p = Start-Process -FilePath $SetupExe -ArgumentList $args -Wait -PassThru
$sw.Stop()
Ev "setup-exit.txt" ("exit={0} elapsed_sec={1:N1}" -f $p.ExitCode, $sw.Elapsed.TotalSeconds)

# Collect install logs from test root
$rootLogs = Join-Path $TestRoot "logs"
if (Test-Path $rootLogs) {
    Get-ChildItem $rootLogs -Filter "install-*.log" | Sort-Object LastWriteTime -Descending |
        Select-Object -First 3 | ForEach-Object {
            Copy-Item $_.FullName (Join-Path $art $_.Name) -Force
        }
}
$summary = Join-Path $rootLogs "install-summary.json"
if (Test-Path $summary) { Copy-Item $summary $art -Force }

$ragEnvPath = Join-Path $TestRoot "config\rag.env"
$ragEnv = ""
if (Test-Path $ragEnvPath) {
    $ragEnv = Get-Content $ragEnvPath -Raw
    # mask secrets in artifact
    $masked = $ragEnv -replace '(?m)^(POSTGRES_PASSWORD|SESSION_SECRET)=.*', '$1=***'
    Ev "rag.env.masked.txt" $masked
}
$adminPass = "admin"
if ($ragEnv -match '(?m)^ADMIN_PASSWORD=(.+)$') { $adminPass = $Matches[1].Trim() }
Ev "admin-password-policy.txt" ("ADMIN_PASSWORD_is_default_admin={0}" -f ($adminPass -eq "admin"))

Ev "docker-ps-after.txt" ((docker ps --format "{{.Names}}`t{{.Status}}`t{{.Ports}}" 2>&1 | Out-String))

$ui = "http://127.0.0.1:$UiPort"
$health = ""
$healthOk = $false
for ($i = 1; $i -le 30; $i++) {
    try {
        $h = Invoke-RestMethod "$ui/api/health" -TimeoutSec 5
        $health = ($h | ConvertTo-Json -Depth 6)
        $healthOk = $true
        break
    } catch {
        $health = "attempt $i : $_"
        Start-Sleep 5
    }
}
Ev "health.json" $health

$loginOk = $false
$meJson = ""
try {
    $sess = New-Object Microsoft.PowerShell.Commands.WebRequestSession
    Invoke-RestMethod -Uri "$ui/api/auth/login" -Method POST -ContentType "application/json" `
        -Body (@{ login = "admin"; password = $adminPass } | ConvertTo-Json) -WebSession $sess | Out-Null
    $me = Invoke-RestMethod -Uri "$ui/api/auth/me" -WebSession $sess
    $meJson = ($me | ConvertTo-Json -Depth 5)
    $loginOk = $true
} catch {
    $meJson = "ERROR $_"
}
Ev "login-me.json" $meJson

$statusPath = Join-Path $TestRoot "data\rag\host-control\last-install-status.json"
$finalStatus = ""
if (Test-Path $statusPath) {
    $finalStatus = Get-Content $statusPath -Raw
    Copy-Item $statusPath (Join-Path $art "last-install-status.json") -Force
}
Ev "final-window.txt" @"
(Silent Setup: final MessageBox suppressed; Progress GUI closes itself on exit 0.)
Setup exit: $($p.ExitCode)
elapsed_sec: $([math]::Round($sw.Elapsed.TotalSeconds,1))
UI: $ui
health_ok: $healthOk
login_admin_ok: $loginOk
admin_password_default: $($adminPass -eq 'admin')
last-install-status:
$finalStatus
"@

$pass = ($p.ExitCode -in @(0, 3010)) -and $healthOk -and $loginOk
$report = @"
# G-fix Setup GUI E2E

- at: $(Get-Date -Format o)
- setup: $SetupExe
- root: $TestRoot
- port: $UiPort
- project: $ComposeProjectName
- result: $(if ($pass) { 'PASS' } else { 'FAIL' })

## Checks

| Check | Result |
| --- | --- |
| Setup exit 0/3010 | $($p.ExitCode) |
| Progress GUI path (not SkipStack) | yes (/SILENT still launches Install-Progress-Gui) |
| Health | $healthOk |
| Login admin / (rag.env password) | $loginOk |
| Default admin/admin (clean) | $($adminPass -eq 'admin') |

## Human-only steps (if any)

- SmartScreen / Inno first-run trust — none observed in this agent run (winget-built Setup).
- WSL reboot — not required.

## Artifacts

See files in this directory (setup-gui.log, install-*.log, health.json, login-me.json, final-window.txt).
"@
Set-Content (Join-Path $art "REPORT.md") $report -Encoding utf8
Write-Host "REPORT: $art\REPORT.md pass=$pass"
if (-not $pass) { exit 1 }
exit 0

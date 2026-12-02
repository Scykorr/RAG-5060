# WinForms мастер «Проверка системы» (без новых зависимостей). Exit 0 = продолжить установку.
param(
    [string]$StatusOut = "",
    [string]$LogDir = ""
)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$ErrorActionPreference = "Continue"
$here = $PSScriptRoot
if (-not $LogDir) { $LogDir = Join-Path $env:TEMP "rag5060-setup" }
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$log = Join-Path $LogDir ("syscheck-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".log")

$form = New-Object System.Windows.Forms.Form
$form.Text = "RAG5060 — Проверка системы"
$form.Size = New-Object System.Drawing.Size(720, 520)
$form.StartPosition = "CenterScreen"
$form.Font = New-Object System.Drawing.Font("Segoe UI", 10)

$box = New-Object System.Windows.Forms.TextBox
$box.Multiline = $true
$box.ScrollBars = "Vertical"
$box.ReadOnly = $true
$box.Dock = "Top"
$box.Height = 360
$form.Controls.Add($box)

$panel = New-Object System.Windows.Forms.FlowLayoutPanel
$panel.Dock = "Bottom"
$panel.Height = 90
$form.Controls.Add($panel)

function Write-Ui([string]$t) {
    $box.AppendText("$t`r`n")
    Add-Content $log $t -Encoding utf8
}

function Refresh-Checks {
    $box.Clear()
    Write-Ui "Проверка…"
    $r = & (Join-Path $here "Test-Prerequisites.ps1") -AsObject
    $script:last = $r
    Write-Ui ("Windows: " + $(if ($r.windows.ok) { "OK" } else { "НУЖНО" }) + " — $($r.windows.detail)")
    Write-Ui ("x64: " + $(if ($r.arch64.ok) { "OK" } else { "НУЖНО" }))
    Write-Ui ("Виртуализация: " + $(if ($r.virtualization.ok) { "OK" } else { "ПРОВЕРЬТЕ в BIOS" }) + " — $($r.virtualization.detail)")
    Write-Ui ("WSL2: " + $(if ($r.wsl2.ok) { "OK" } else { "НЕ УСТАНОВЛЕН" }) + " — $($r.wsl2.detail)")
    Write-Ui ("Docker: installed=$($r.docker.installed) running=$($r.docker.running) — $($r.docker.detail)")
    Write-Ui ("Диск $($r.disk.drive): free=$($r.disk.free_gb) ГБ (нужно ≥$($r.disk.min_gb)) — " + $(if ($r.disk.ok) { "OK" } else { "МАЛО МЕСТА" }))
    Write-Ui ("RAM: $($r.ram.gb) ГБ — " + $(if ($r.ram.ok) { "OK" } else { "мало" }))
    Write-Ui ("Сеть (github.com): " + $(if ($r.network.ok) { "OK" } else { "НЕТ" }) + " — $($r.network.detail)")
    Write-Ui ("Итого ready=$($r.ready)")
    if ($StatusOut) { ($r | ConvertTo-Json -Depth 6) | Set-Content $StatusOut -Encoding utf8 }
    $btnContinue.Enabled = [bool]$r.ready
}

$btnRefresh = New-Object System.Windows.Forms.Button
$btnRefresh.Text = "Повторить проверку"
$btnRefresh.AutoSize = $true
$btnRefresh.Add_Click({ Refresh-Checks })
$panel.Controls.Add($btnRefresh)

$btnWsl = New-Object System.Windows.Forms.Button
$btnWsl.Text = "Установить WSL2"
$btnWsl.AutoSize = $true
$btnWsl.Add_Click({
    Write-Ui "Запуск установки WSL2…"
    $p = Start-Process powershell -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $here "Ensure-Prerequisites.ps1"),
        "-Action", "InstallWsl", "-LogPath", $log, "-ResumeScript", (Join-Path $here "Ensure-Prerequisites.ps1")
    ) -Wait -PassThru -WindowStyle Hidden
    Write-Ui "WSL exit=$($p.ExitCode) (3010 = нужна перезагрузка; установка продолжится через RunOnce)"
    if ($p.ExitCode -eq 3010) {
        [System.Windows.Forms.MessageBox]::Show(
            "После установки WSL нужна перезагрузка. Нажмите OK, перезагрузите ПК — установка RAG продолжит сама.",
            "RAG5060"
        )
    }
    Refresh-Checks
})
$panel.Controls.Add($btnWsl)

$btnDocker = New-Object System.Windows.Forms.Button
$btnDocker.Text = "Установить Docker Desktop"
$btnDocker.AutoSize = $true
$btnDocker.Add_Click({
    Write-Ui "Скачивание и тихая установка Docker Desktop (нужен интернет)…"
    $p = Start-Process powershell -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $here "Ensure-Prerequisites.ps1"),
        "-Action", "InstallDocker", "-LogPath", $log
    ) -Wait -PassThru -WindowStyle Hidden
    Write-Ui "Docker install exit=$($p.ExitCode)"
    Refresh-Checks
})
$panel.Controls.Add($btnDocker)

$btnStartDocker = New-Object System.Windows.Forms.Button
$btnStartDocker.Text = "Запустить Docker"
$btnStartDocker.AutoSize = $true
$btnStartDocker.Add_Click({
    Write-Ui "Запуск Docker Desktop (до 3 мин)…"
    $p = Start-Process powershell -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", (Join-Path $here "Ensure-Prerequisites.ps1"),
        "-Action", "StartDocker", "-LogPath", $log
    ) -Wait -PassThru -WindowStyle Hidden
    Write-Ui "StartDocker exit=$($p.ExitCode)"
    Refresh-Checks
})
$panel.Controls.Add($btnStartDocker)

$btnContinue = New-Object System.Windows.Forms.Button
$btnContinue.Text = "Продолжить установку"
$btnContinue.AutoSize = $true
$btnContinue.Enabled = $false
$btnContinue.Add_Click({ $form.DialogResult = [System.Windows.Forms.DialogResult]::OK; $form.Close() })
$panel.Controls.Add($btnContinue)

$btnCancel = New-Object System.Windows.Forms.Button
$btnCancel.Text = "Отмена"
$btnCancel.AutoSize = $true
$btnCancel.Add_Click({ $form.DialogResult = [System.Windows.Forms.DialogResult]::Cancel; $form.Close() })
$panel.Controls.Add($btnCancel)

Refresh-Checks
$result = $form.ShowDialog()
if ($result -eq [System.Windows.Forms.DialogResult]::OK) { exit 0 }
exit 1

# Окно прогресса установки стека (лог + этапы). Exit 0 = успех.
param(
    [Parameter(Mandatory = $true)]
    [string]$AppPath,
    [string]$LogDir = "",
    [string]$ImageTag = ""
)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$ErrorActionPreference = "Continue"
if (-not $LogDir) { $LogDir = Join-Path $env:TEMP "rag5060-setup" }
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$log = Join-Path $LogDir ("install-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".log")
$stackScript = Join-Path $PSScriptRoot "Install-Stack.ps1"

$form = New-Object System.Windows.Forms.Form
$form.Text = "RAG5060 — Загрузка и запуск"
$form.Size = New-Object System.Drawing.Size(760, 480)
$form.StartPosition = "CenterScreen"
$form.Font = New-Object System.Drawing.Font("Segoe UI", 10)

$status = New-Object System.Windows.Forms.Label
$status.Dock = "Top"
$status.Height = 36
$status.Text = "Подготовка…"
$form.Controls.Add($status)

$prog = New-Object System.Windows.Forms.ProgressBar
$prog.Dock = "Top"
$prog.Height = 24
$prog.Style = "Marquee"
$form.Controls.Add($prog)

$box = New-Object System.Windows.Forms.TextBox
$box.Multiline = $true
$box.ScrollBars = "Vertical"
$box.ReadOnly = $true
$box.Dock = "Fill"
$form.Controls.Add($box)

$panel = New-Object System.Windows.Forms.FlowLayoutPanel
$panel.Dock = "Bottom"
$panel.Height = 48
$form.Controls.Add($panel)

$btnRetry = New-Object System.Windows.Forms.Button
$btnRetry.Text = "Повторить"
$btnRetry.Enabled = $false
$btnRetry.AutoSize = $true
$panel.Controls.Add($btnRetry)

$btnClose = New-Object System.Windows.Forms.Button
$btnClose.Text = "Закрыть"
$btnClose.AutoSize = $true
$btnClose.Enabled = $false
$panel.Controls.Add($btnClose)

$script:exitCode = 1
$script:busy = $false

function Append-Log([string]$t) {
    $box.AppendText("$t`r`n")
    Add-Content $log $t -Encoding utf8
}

function Start-StackJob {
    if ($script:busy) { return }
    $script:busy = $true
    $btnRetry.Enabled = $false
    $btnClose.Enabled = $false
    $prog.Style = "Marquee"
    $status.Text = "Скачивание образов и запуск стека…"
    Append-Log "=== старт Install-Stack log=$log ==="
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
    $args = @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
        "-File", $stackScript, "-AppPath", $AppPath, "-LogPath", $log
    )
    if ($ImageTag) { $args += @("-ImageTag", $ImageTag) }
    $psi.Arguments = ($args | ForEach-Object { if ($_ -match '\s') { "`"$_`"" } else { $_ } }) -join " "
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $p = New-Object System.Diagnostics.Process
    $p.StartInfo = $psi
    [void]$p.Start()
    $timer = New-Object System.Windows.Forms.Timer
    $timer.Interval = 800
    $timer.Add_Tick({
        while (-not $p.StandardOutput.EndOfStream) {
            $line = $p.StandardOutput.ReadLine()
            if ($null -ne $line) { Append-Log $line }
        }
        if ($p.HasExited) {
            $timer.Stop()
            $script:busy = $false
            $script:exitCode = $p.ExitCode
            if ($p.ExitCode -eq 0) {
                $status.Text = "Готово"
                $prog.Style = "Continuous"
                $prog.Value = 100
                Append-Log "OK"
                $form.DialogResult = [System.Windows.Forms.DialogResult]::OK
                $form.Close()
            } else {
                $status.Text = "Ошибка (код $($p.ExitCode)). Проверьте сеть и нажмите «Повторить»."
                $prog.Style = "Continuous"
                $prog.Value = 0
                $btnRetry.Enabled = $true
                $btnClose.Enabled = $true
            }
        }
    })
    $timer.Start()
}

$btnRetry.Add_Click({ Start-StackJob })
$btnClose.Add_Click({ $form.DialogResult = [System.Windows.Forms.DialogResult]::Cancel; $form.Close() })

$form.Add_Shown({ Start-StackJob })
$result = $form.ShowDialog()
if ($result -eq [System.Windows.Forms.DialogResult]::OK) { exit 0 }
exit $script:exitCode

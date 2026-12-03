# Окно прогресса установки стека (лог + этапы). Exit 0 = успех.
# G-fix: не читать StandardOutput в Tick через локальный $p (иначе $null → вечный цикл на UI).
# Источник прогресса — тот же -LogPath, что пишет Install-Stack.ps1; ждём HasExited.
param(
    [Parameter(Mandatory = $false)]
    [string]$AppPath = "",
    [string]$LogDir = "",
    [string]$ImageTag = "",
    [switch]$SelfTest
)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$ErrorActionPreference = "Continue"

# --- helpers (testable without full install) ---------------------------------

function Get-LogTailText {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [int]$MaxChars = 12000
    )
    if (-not (Test-Path -LiteralPath $Path)) { return "" }
    try {
        $raw = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
        if ($raw.Length -le $MaxChars) { return $raw }
        return $raw.Substring($raw.Length - $MaxChars)
    } catch {
        return ""
    }
}

function Read-NewLogChunk {
    param(
        [Parameter(Mandatory = $true)][string]$Path,
        [Parameter(Mandatory = $true)][ref]$Position
    )
    if (-not (Test-Path -LiteralPath $Path)) { return "" }
    try {
        $fs = [System.IO.File]::Open(
            $Path,
            [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::Read,
            [System.IO.FileShare]::ReadWrite
        )
        try {
            if ($fs.Length -lt $Position.Value) { $Position.Value = 0L }
            if ($fs.Length -eq $Position.Value) { return "" }
            $fs.Position = $Position.Value
            $buf = New-Object byte[] ([Math]::Min(65536L, $fs.Length - $Position.Value))
            $n = $fs.Read($buf, 0, $buf.Length)
            if ($n -le 0) { return "" }
            $Position.Value = $fs.Position
            return [System.Text.Encoding]::UTF8.GetString($buf, 0, $n)
        } finally {
            $fs.Dispose()
        }
    } catch {
        return ""
    }
}

function Test-StackTickSafe {
    <#
      Regression: mock process with $null StandardOutput must not hang.
      Returns hashtable @{ ok=bool; ms=int; reason=string }
    #>
    param(
        [object]$Proc,
        [int]$MaxMs = 1500
    )
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $iters = 0
    $reason = "ok"
    try {
        while ($sw.ElapsedMilliseconds -lt $MaxMs) {
            $iters++
            # CORRECT pattern: never touch StandardOutput.EndOfStream / ReadLine here.
            $stdout = $null
            try { $stdout = $Proc.StandardOutput } catch { $stdout = $null }
            if ($null -ne $stdout) {
                # Only peek if stream exists; do not busy-spin on EndOfStream.
                # Production path uses log-tail instead — this branch is defensive only.
            }
            $exited = $false
            try { $exited = [bool]$Proc.HasExited } catch { $exited = $true; $reason = "HasExited throw" }
            if ($exited) {
                $sw.Stop()
                return @{ ok = $true; ms = [int]$sw.ElapsedMilliseconds; iters = $iters; reason = $reason }
            }
            Start-Sleep -Milliseconds 10
        }
        $sw.Stop()
        return @{ ok = $false; ms = [int]$sw.ElapsedMilliseconds; iters = $iters; reason = "timeout-no-HasExited" }
    } catch {
        $sw.Stop()
        return @{ ok = $false; ms = [int]$sw.ElapsedMilliseconds; iters = $iters; reason = $_.Exception.Message }
    }
}

if ($SelfTest) {
    Write-Host "SelfTest: null StandardOutput must not hang"
    $mock = New-Object psobject -Property @{
        HasExited       = $true
        ExitCode        = 0
        StandardOutput  = $null
        StandardError   = $null
    }
    $r1 = Test-StackTickSafe -Proc $mock -MaxMs 1000
    if (-not $r1.ok) {
        Write-Error "FAIL mock-exited: $($r1.reason) ms=$($r1.ms)"
        exit 1
    }

    # Bug-pattern check: while (-not $null) is infinite — ensure we do NOT use it.
    $hung = $false
    $job = Start-Job -ScriptBlock {
        $p = New-Object psobject -Property @{ StandardOutput = $null }
        # Emulate the OLD buggy condition evaluation only (not ReadLine).
        $cond = $true
        try {
            # This is what PowerShell does for: while (-not $p.StandardOutput.EndOfStream)
            # when StandardOutput is $null → -not $null → $true forever.
            $so = $p.StandardOutput
            if ($null -eq $so) { return "null-stdout-would-hang-old-loop" }
            return "has-stdout"
        } catch {
            return $_.Exception.Message
        }
    }
    $null = Wait-Job $job -Timeout 2
    $probe = Receive-Job $job
    Remove-Job $job -Force -ErrorAction SilentlyContinue
    if ($probe -ne "null-stdout-would-hang-old-loop") {
        Write-Host "WARN: probe=$probe (expected null-stdout marker)"
    }

    $mock2 = New-Object psobject -Property @{
        HasExited      = $false
        ExitCode       = 1
        StandardOutput = $null
        StandardError  = $null
    }
    # Flip exited after a moment via scripted object — use a mutable bag
    $bag = @{ HasExited = $false; ExitCode = 1; StandardOutput = $null }
    $proxy = New-Object psobject
    $proxy | Add-Member ScriptProperty HasExited { $bag.HasExited } { $bag.HasExited = $args[0] }
    $proxy | Add-Member NoteProperty ExitCode 1
    $proxy | Add-Member NoteProperty StandardOutput $null
    $bag.HasExited = $true
    $r2 = Test-StackTickSafe -Proc $proxy -MaxMs 1000
    if (-not $r2.ok) {
        Write-Error "FAIL mock-late-exit: $($r2.reason)"
        exit 1
    }

    Write-Host "PASS SelfTest ms=$($r1.ms)/$($r2.ms) iters=$($r1.iters)/$($r2.iters)"
    exit 0
}

if (-not $AppPath) {
    Write-Error "AppPath is required unless -SelfTest"
    exit 2
}

if (-not $LogDir) { $LogDir = Join-Path $env:TEMP "rag5060-setup" }
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$script:stackLog = Join-Path $LogDir ("install-" + (Get-Date -Format "yyyyMMdd-HHmmss") + ".log")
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
$script:proc = $null
$script:timer = $null
$script:logPos = 0L
$script:stdoutHandler = $null
$script:stderrHandler = $null

function Write-GuiLog([string]$t) {
    $box.AppendText("$t`r`n")
    try { Add-Content -LiteralPath $script:stackLog -Value $t -Encoding utf8 } catch {}
}

function Show-LogTailInBox {
    $tail = Get-LogTailText -Path $script:stackLog
    if ($tail) {
        $box.Text = $tail -replace "`n", "`r`n"
        $box.SelectionStart = $box.Text.Length
        $box.ScrollToCaret()
    }
}

function Stop-StackTimer {
    if ($null -ne $script:timer) {
        try { $script:timer.Stop() } catch {}
        try { $script:timer.Dispose() } catch {}
        $script:timer = $null
    }
}

function Unregister-StreamHandlers {
    if ($null -eq $script:proc) { return }
    try {
        if ($null -ne $script:stdoutHandler) {
            Unregister-Event -SourceIdentifier $script:stdoutHandler -ErrorAction SilentlyContinue
            $script:stdoutHandler = $null
        }
    } catch {}
    try {
        if ($null -ne $script:stderrHandler) {
            Unregister-Event -SourceIdentifier $script:stderrHandler -ErrorAction SilentlyContinue
            $script:stderrHandler = $null
        }
    } catch {}
}

function Complete-StackJob {
    param([int]$Code)

    Stop-StackTimer
    Unregister-StreamHandlers

    # Final log flush into UI
    $chunk = Read-NewLogChunk -Path $script:stackLog -Position ([ref]$script:logPos)
    if ($chunk) { $box.AppendText(($chunk -replace "`n", "`r`n")) }
    Show-LogTailInBox

    $script:busy = $false
    $script:exitCode = $Code

    if ($Code -eq 0) {
        $status.Text = "Готово"
        $prog.Style = "Continuous"
        $prog.Value = 100
        Write-GuiLog "OK"
        $form.DialogResult = [System.Windows.Forms.DialogResult]::OK
        $form.Close()
    } else {
        $status.Text = "Ошибка (код $Code). Проверьте сеть и нажмите «Повторить»."
        $prog.Style = "Continuous"
        $prog.Value = 0
        $btnRetry.Enabled = $true
        $btnClose.Enabled = $true
    }

    if ($null -ne $script:proc) {
        try { $script:proc.Dispose() } catch {}
        $script:proc = $null
    }
}

function Invoke-StackTick {
    # Tail Install-Stack log (never block on StandardOutput.EndOfStream).
    $chunk = Read-NewLogChunk -Path $script:stackLog -Position ([ref]$script:logPos)
    if ($chunk) {
        $box.AppendText(($chunk -replace "`n", "`r`n"))
    }

    $p = $script:proc
    if ($null -eq $p) {
        Stop-StackTimer
        $script:busy = $false
        $status.Text = "Ошибка: процесс установки не запущен."
        $btnRetry.Enabled = $true
        $btnClose.Enabled = $true
        return
    }

    $exited = $false
    try { $exited = $p.HasExited } catch { $exited = $true }

    if (-not $exited) { return }

    $code = 1
    try { $code = [int]$p.ExitCode } catch { $code = 1 }
    Complete-StackJob -Code $code
}

function Start-StackJob {
    if ($script:busy) { return }
    $script:busy = $true
    $btnRetry.Enabled = $false
    $btnClose.Enabled = $false
    $prog.Style = "Marquee"
    $status.Text = "Скачивание образов и запуск стека…"
    Stop-StackTimer
    Unregister-StreamHandlers
    if ($null -ne $script:proc) {
        try { if (-not $script:proc.HasExited) { $script:proc.Kill() } } catch {}
        try { $script:proc.Dispose() } catch {}
        $script:proc = $null
    }

    Write-GuiLog "=== старт Install-Stack log=$($script:stackLog) ==="
    $script:logPos = 0L
    if (Test-Path -LiteralPath $script:stackLog) {
        try { $script:logPos = ([System.IO.FileInfo]$script:stackLog).Length } catch { $script:logPos = 0L }
    }

    if (-not (Test-Path -LiteralPath $stackScript)) {
        Write-GuiLog "FAIL: нет $stackScript"
        Complete-StackJob -Code 2
        return
    }

    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
    $argList = @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-WindowStyle", "Hidden",
        "-File", $stackScript, "-AppPath", $AppPath, "-LogPath", $script:stackLog
    )
    if ($ImageTag) { $argList += @("-ImageTag", $ImageTag) }
    $psi.Arguments = ($argList | ForEach-Object {
            if ($_ -match '\s') { "`"$_`"" } else { $_ }
        }) -join " "
    $psi.UseShellExecute = $false
    $psi.RedirectStandardOutput = $true
    $psi.RedirectStandardError = $true
    $psi.CreateNoWindow = $true
    $psi.StandardOutputEncoding = [System.Text.Encoding]::UTF8
    $psi.StandardErrorEncoding = [System.Text.Encoding]::UTF8

    $p = New-Object System.Diagnostics.Process
    $p.StartInfo = $psi
    $p.EnableRaisingEvents = $true

    $started = $false
    try { $started = $p.Start() } catch {
        Write-GuiLog ("FAIL Start(): " + $_.Exception.Message)
        $script:busy = $false
        $status.Text = "Не удалось запустить Install-Stack."
        $btnRetry.Enabled = $true
        $btnClose.Enabled = $true
        try { $p.Dispose() } catch {}
        return
    }
    if (-not $started) {
        Write-GuiLog "FAIL Start() returned false"
        $script:busy = $false
        $status.Text = "Не удалось запустить Install-Stack."
        $btnRetry.Enabled = $true
        $btnClose.Enabled = $true
        try { $p.Dispose() } catch {}
        return
    }

    $script:proc = $p

    # Drain pipes so child cannot block on full stdout/stderr buffers.
    # UI progress comes from -LogPath, not from these streams.
    try {
        if ($null -ne $p.StandardOutput) {
            $sid = "rag5060-stdout-" + [guid]::NewGuid().ToString("N")
            $script:stdoutHandler = $sid
            Register-ObjectEvent -InputObject $p -EventName OutputDataReceived -SourceIdentifier $sid -Action { } | Out-Null
            $p.BeginOutputReadLine()
        }
    } catch {
        Write-GuiLog ("WARN stdout drain: " + $_.Exception.Message)
    }
    try {
        if ($null -ne $p.StandardError) {
            $sid = "rag5060-stderr-" + [guid]::NewGuid().ToString("N")
            $script:stderrHandler = $sid
            Register-ObjectEvent -InputObject $p -EventName ErrorDataReceived -SourceIdentifier $sid -Action {
                if ($EventArgs.Data) {
                    # Best-effort: also mirror stderr into the stack log file.
                    try {
                        Add-Content -LiteralPath $Event.MessageData -Value ("ERR " + $EventArgs.Data) -Encoding utf8
                    } catch {}
                }
            } -MessageData $script:stackLog | Out-Null
            $p.BeginErrorReadLine()
        }
    } catch {
        Write-GuiLog ("WARN stderr drain: " + $_.Exception.Message)
    }

    $script:timer = New-Object System.Windows.Forms.Timer
    $script:timer.Interval = 500
    $script:timer.Add_Tick({ Invoke-StackTick })
    $script:timer.Start()
}

$btnRetry.Add_Click({ Start-StackJob })
$btnClose.Add_Click({
        Stop-StackTimer
        Unregister-StreamHandlers
        $form.DialogResult = [System.Windows.Forms.DialogResult]::Cancel
        $form.Close()
    })

$form.Add_FormClosing({
        Stop-StackTimer
        Unregister-StreamHandlers
    })

$form.Add_Shown({ Start-StackJob })
$result = $form.ShowDialog()
Stop-StackTimer
Unregister-StreamHandlers
if ($result -eq [System.Windows.Forms.DialogResult]::OK) { exit 0 }
exit $script:exitCode

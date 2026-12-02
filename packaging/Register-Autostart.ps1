# Writes HKCU Run for the interactive user (runasoriginaluser from Inno).
param(
    [Parameter(Mandatory = $true)]
    [string]$InstallRoot,
    [switch]$Remove
)
$ErrorActionPreference = "Stop"
$name = "RAG5060"
$path = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$script = Join-Path $InstallRoot "app\scripts\windows\Autostart-Rag.ps1"
if ($Remove) {
    Remove-ItemProperty -Path $path -Name $name -ErrorAction SilentlyContinue
    Write-Host "Autostart removed for $env:USERNAME"
    exit 0
}
if (-not (Test-Path $script)) { throw "Missing $script" }
$val = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" -InstallRoot `"$InstallRoot`""
New-Item -Path $path -Force | Out-Null
Set-ItemProperty -Path $path -Name $name -Value $val
Write-Host "Autostart set for user=$env:USERNAME → $val"

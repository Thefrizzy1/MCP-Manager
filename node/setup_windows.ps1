# One step to install or update the Plutus node on Windows and start it at every boot.
# Run in an elevated PowerShell (Run as administrator), from anywhere:
#
#   irm https://raw.githubusercontent.com/Thefrizzy1/MCP-Manager/main/node/setup_windows.ps1 | iex
#
# It keeps an existing node.json, downloads the current node program next to it,
# finds a Python to run it with, registers the "Plutus node" task (starts at boot,
# nobody needs to be logged in) and starts it. No passwords are asked for or stored.
$ErrorActionPreference = "Stop"
$dir = if ($env:PLUTUS_NODE_DIR) { $env:PLUTUS_NODE_DIR } else { "C:\PlutusNode" }
$raw = "https://raw.githubusercontent.com/Thefrizzy1/MCP-Manager/main/node"

$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) { throw "Open PowerShell with 'Run as administrator' and run this again." }

New-Item -ItemType Directory -Force -Path $dir | Out-Null
if (-not (Test-Path "$dir\node.json")) {
    throw "No node.json in $dir. Create it first (see node/README.md), then run this again."
}
$cfg = Get-Content "$dir\node.json" -Raw | ConvertFrom-Json

# The node program: download to a temp name first, so a failed download never leaves a broken node.
Invoke-WebRequest "$raw/plutus_node.py" -OutFile "$dir\plutus_node.py.new" -UseBasicParsing
if ((Get-Item "$dir\plutus_node.py.new").Length -lt 5000) { throw "The download looks wrong; nothing was changed." }
Move-Item "$dir\plutus_node.py.new" "$dir\plutus_node.py" -Force

# A Python to run it with: the one on PATH, else the one that ships with a portable ComfyUI.
$python = (Get-Command python -ErrorAction SilentlyContinue).Source
if ($python -and $python -like "*WindowsApps*") { $python = $null }      # the Store stub, not a real Python
if (-not $python -and $cfg.comfy_dir) {
    $try = Join-Path (Split-Path -Parent ($cfg.comfy_dir -replace "/", "\")) "python_embeded\python.exe"
    if (Test-Path $try) { $python = $try }
}
if (-not $python) { throw "No Python found. Install Python 3 or set comfy_dir in node.json to a portable ComfyUI." }

$action = New-ScheduledTaskAction -Execute $python -Argument "`"$dir\plutus_node.py`"" -WorkingDirectory $dir
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
Stop-ScheduledTask -TaskName "Plutus node" -ErrorAction SilentlyContinue
Register-ScheduledTask -TaskName "Plutus node" -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Force | Out-Null
Start-ScheduledTask -TaskName "Plutus node"

# Wake-on-LAN needs Fast Startup off, or the network card is powered down after a shutdown.
$fast = (Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power" -ErrorAction SilentlyContinue).HiberbootEnabled
Write-Host "Plutus node installed with $python and started. It shows on the Overview within a minute."
if ($fast -eq 1) {
    Write-Host "Note: Fast Startup is ON, so this PC cannot be woken over the network after a shutdown."
    Write-Host "      Turn it off: Control Panel > Power Options > Choose what the power buttons do."
}

# Registra HMI Lite como tarea de Windows que arranca con el equipo y se reinicia si se detiene.
# Ejecutar en PowerShell como administrador desde la carpeta de instalación de HMI Lite.
param(
    [string]$InstallDir = (Get-Location).Path,
    [string]$DataDir = "C:\ProgramData\InduGestor\HMI",
    [int]$Port = 8765,
    [string]$AllowedNetworks = ""
)

New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
$python = Join-Path $InstallDir ".venv\Scripts\python.exe"
$command = "`$env:HMI_DB_PATH='$DataDir\hmi-lite.db'; `$env:HMI_ALLOWED_NETWORKS='$AllowedNetworks'; " +
    "& '$python' -m indugestor_hmi serve --host 0.0.0.0 --port $Port"

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -Command $command" -WorkingDirectory $InstallDir
$trigger = New-ScheduledTaskTrigger -AtStartup
$settings = New-ScheduledTaskSettingsSet -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest

Register-ScheduledTask -TaskName "InduGestor HMI Lite" -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Force | Out-Null
Write-Host "Tarea registrada. Iníciala con: Start-ScheduledTask -TaskName 'InduGestor HMI Lite'"

# Registers the FILE INTAKE task only; no automatic Sellmate login/download.
param([Parameter(Mandatory=$true)][string]$PythonExe,
      [Parameter(Mandatory=$true)][string]$DataDirectory)
$ErrorActionPreference = 'Stop'
$python = (Resolve-Path -LiteralPath $PythonExe).Path
$collector = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'collect.py')).Path
$data = [IO.Path]::GetFullPath($DataDirectory)
$inbox = Join-Path $data 'inbox'
$archive = Join-Path $data 'archive'
New-Item -ItemType Directory -Force -Path $inbox,$archive | Out-Null
$name = 'MISHARP Sellmate File Intake'
if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
    throw 'Task already exists; inspect before replacing.'
}
$action = New-ScheduledTaskAction -Execute $python -Argument "`"$collector`" --inbox `"$inbox`" --archive `"$archive`"" -WorkingDirectory $PSScriptRoot
$trigger = New-ScheduledTaskTrigger -Daily -At 6am
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 20)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Description 'Validate and archive manually exported Sellmate files; no remote updates.'

<#
.SYNOPSIS
  Uninstall the sonar_sync daemon and its scheduled task / startup shortcut.

.DESCRIPTION
  * Removes the Task Scheduler entry "SonarSync" (if present).
  * Removes the Startup-folder shortcut (if present).
  * Optionally kills any running pythonw.exe that is running sonar_sync.pyw.
  * Optionally deletes C:\audio-tools (pass -RemoveTools).
#>
[CmdletBinding()]
param(
  [string]$TaskName = 'SonarSync',
  [string]$StartupShortcut = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\sonar_sync.lnk",
  [string]$ScriptPath = 'C:\audio-tools\sonar_sync.pyw',
  [switch]$KillRunning,
  [switch]$RemoveTools
)

$ErrorActionPreference = 'Continue'

$task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($task) {
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
  Write-Host "Unregistered task '$TaskName'."
} else {
  Write-Host "Task '$TaskName' not found; nothing to remove from Task Scheduler."
}

if (Test-Path $StartupShortcut) {
  Remove-Item $StartupShortcut -Force
  Write-Host "Removed startup shortcut: $StartupShortcut"
}

if ($KillRunning) {
  Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like "*$ScriptPath*" } |
    ForEach-Object {
      Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
      Write-Host "Killed sonar_sync process (PID $($_.ProcessId))"
    }
}

if ($RemoveTools) {
  Remove-Item 'C:\audio-tools' -Recurse -Force -ErrorAction SilentlyContinue
  Write-Host "Removed C:\audio-tools"
}

Write-Host "Done."
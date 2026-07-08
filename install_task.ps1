<#
.SYNOPSIS
  Register the sonar_sync daemon with Windows Task Scheduler.

.DESCRIPTION
  Must be run from an ELEVATED PowerShell prompt. Creates a "AtLogon" task
  that runs `pythonw.exe C:\audio-tools\sonar_sync.pyw` whenever the
  current user signs in.

  Settings applied:
    * Trigger  : AtLogon (current user)
    * RunLevel : HighestAvailable
    * MultipleInstances : IgnoreNew (don't start a second copy)
    * ExecutionTimeLimit : PT0S (no auto-stop; replaces the 3-day cap)
    * RestartOnFailure : up to 3 retries, 1-minute interval
    * StartWhenAvailable : true (run if the trigger window was missed)

  The XML form is also written to C:\audio-tools\sonar_sync.xml so the
  task can be inspected or re-imported via `schtasks /create /xml`.

  If a Startup-folder shortcut was previously installed by the agent, this
  script removes it so the daemon is launched from exactly one place.
#>

[CmdletBinding()]
param(
  [string]$TaskName = 'SonarSync',
  [string]$ScriptPath = 'C:\audio-tools\sonar_sync.pyw',
  [string]$Pythonw = 'C:\Users\berg\AppData\Local\Programs\Python\Python314\pythonw.exe',
  [string]$StartupShortcut = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\Startup\sonar_sync.lnk"
)

$ErrorActionPreference = 'Stop'

# Sanity checks
if (-not (Test-Path $ScriptPath))         { throw "Script not found: $ScriptPath" }
if (-not (Test-Path $Pythonw))            { throw "pythonw.exe not found: $Pythonw" }
if (-not ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
  throw "This script must be run from an ELEVATED PowerShell prompt."
}

# 1. Build the XML so we can re-import with schtasks or Register-ScheduledTask
$xml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.4" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Author>sonar_sync</Author>
    <Description>Keeps the Windows Default Playback Device in sync with SteelSeries Sonar's active hardware route.</Description>
    <URI>\$TaskName</URI>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <Delay>PT0S</Delay>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <GroupId>S-1-5-4</GroupId>
      <RunLevel>HighestAvailable</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>3</Count>
    </RestartOnFailure>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>$Pythonw</Command>
      <Arguments>$ScriptPath</Arguments>
      <WorkingDirectory>C:\audio-tools</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"@
$xmlPath = Join-Path (Split-Path $ScriptPath) 'sonar_sync.xml'
$xmlPath | Write-Host
[System.IO.File]::WriteAllText($xmlPath, $xml, [System.Text.Encoding]::Unicode)
Write-Host "Wrote task definition to $xmlPath"

# 2. Remove any existing task with the same name
$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existing) {
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
  Write-Host "Removed existing task '$TaskName'"
}

# 3. Register the task
Register-ScheduledTask -TaskName $TaskName -Xml $xml -Force | Out-Null
Write-Host "Registered scheduled task '$TaskName'."

# 4. Remove the Startup shortcut to avoid double-launch
if (Test-Path $StartupShortcut) {
  Remove-Item $StartupShortcut -Force
  Write-Host "Removed Startup-folder shortcut $StartupShortcut (Task Scheduler now owns the launch)."
}

Get-ScheduledTask -TaskName $TaskName | Format-List TaskName, State, Author, Description
Write-Host "`nTask Scheduler registration complete. Sign out and back in (or run 'Start-ScheduledTask -TaskName $TaskName') to launch the daemon."
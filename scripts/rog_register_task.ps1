# Register (or replace) the daily task "omaha-iwaku-edinet" for the current user. Keep this file ASCII only.
# The task runs only while this user is logged on (no password is stored).
param([string]$At = '01:30')

$repo = Split-Path -Parent $PSScriptRoot
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -WorkingDirectory $repo `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File $repo\scripts\rog_edinet_nightly.ps1"
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 8) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
# Not $env:USERDOMAIN: over SSH it is WORKGROUP and registration fails (0x80070534).
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive
Register-ScheduledTask -TaskName 'omaha-iwaku-edinet' -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Force | Out-Null
Get-ScheduledTask -TaskName 'omaha-iwaku-edinet' | Format-List TaskName, State

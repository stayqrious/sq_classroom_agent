# Stops the agent, removes the Chrome policy it wrote, and deletes it.
#Requires -RunAsAdministrator
$ErrorActionPreference = "Continue"

$TaskName = "StayQrious Classroom Agent"
$InstallDir = Join-Path $env:ProgramFiles "StayQrious\Classroom"
$Exe = Join-Path $InstallDir "sq-classroom.exe"

Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
Get-Process sq-classroom -ErrorAction SilentlyContinue | Stop-Process -Force
if (Test-Path $Exe) { & $Exe cleanup }
Remove-Item -Recurse -Force $InstallDir -ErrorAction SilentlyContinue
Remove-Item -Recurse -Force (Join-Path $env:ProgramData "StayQrious\Classroom") -ErrorAction SilentlyContinue
Write-Host "Uninstalled."

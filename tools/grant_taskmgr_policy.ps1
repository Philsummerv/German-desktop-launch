# Run elevated (setup_gate.py does this with one UAC prompt).
# Creates HKCU\...\Policies\System for the given user and lets that user set values there,
# so the non-admin gate can toggle DisableTaskMgr while it is open.
param([Parameter(Mandatory)][string]$Sid, [Parameter(Mandatory)][string]$User)
$ErrorActionPreference = 'Stop'
$path = "Registry::HKEY_USERS\$Sid\Software\Microsoft\Windows\CurrentVersion\Policies\System"
if (-not (Test-Path $path)) { New-Item -Path $path -Force | Out-Null }
$acl = Get-Acl $path
$rule = New-Object System.Security.AccessControl.RegistryAccessRule($User, 'ReadKey, SetValue', 'Allow')
$acl.AddAccessRule($rule)
Set-Acl -Path $path -AclObject $acl

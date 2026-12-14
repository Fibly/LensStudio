param([Parameter(Mandatory=$true)][string]$Root,[Parameter(Mandatory=$true)][string]$Output)
$ErrorActionPreference='Stop'
$readonlyRoot=(Resolve-Path -LiteralPath $Root).Path
$readonlyWorkspace=[System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..')).TrimEnd('\')+'\'
if (-not $readonlyRoot.StartsWith($readonlyWorkspace,[System.StringComparison]::OrdinalIgnoreCase)) {throw 'Read-only probe must target the owned workspace candidate'}
$readonlyOutput=[System.IO.Path]::GetFullPath($Output)
New-Item -ItemType Directory -Force -Path $readonlyOutput | Out-Null
$readonlyAcl=Get-Acl -LiteralPath $readonlyRoot
$readonlyOriginal=$readonlyAcl.GetSecurityDescriptorSddlForm([System.Security.AccessControl.AccessControlSections]::Access)
[System.IO.File]::WriteAllText((Join-Path $readonlyOutput 'acl-before.sddl'),$readonlyOriginal)
$readonlySid=[System.Security.Principal.WindowsIdentity]::GetCurrent().User
$readonlyRule=[System.Security.AccessControl.FileSystemAccessRule]::new($readonlySid,[System.Security.AccessControl.FileSystemRights]::Write,[System.Security.AccessControl.InheritanceFlags]'ContainerInherit,ObjectInherit',[System.Security.AccessControl.PropagationFlags]::None,[System.Security.AccessControl.AccessControlType]::Deny)
$readonlyAcl.AddAccessRule($readonlyRule)
try {
 Set-Acl -LiteralPath $readonlyRoot -AclObject $readonlyAcl
 $readonlyTest=Join-Path $readonlyRoot 'owned-write-denied-probe.tmp'
 $readonlyDenied=$false
 try {[System.IO.File]::WriteAllText($readonlyTest,'probe')}
 catch [System.UnauthorizedAccessException] {$readonlyDenied=$true}
 if (-not $readonlyDenied) {Remove-Item -LiteralPath $readonlyTest -ErrorAction SilentlyContinue;throw 'ACL did not prohibit application-directory writing'}
 & (Join-Path $PSScriptRoot 'qualify_portable.ps1') -Root $readonlyRoot -Output (Join-Path $readonlyOutput 'probes') -Platform offscreen
 if ($LASTEXITCODE) {throw 'Read-only packaged probe failed'}
 @{passed=$true;application_directory_write_denied=$true;probes=6;root=$readonlyRoot} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $readonlyOutput 'report.json')
}
finally {
 $readonlyRestore=Get-Acl -LiteralPath $readonlyRoot
 $readonlyRestore.SetSecurityDescriptorSddlForm($readonlyOriginal,[System.Security.AccessControl.AccessControlSections]::Access)
 Set-Acl -LiteralPath $readonlyRoot -AclObject $readonlyRestore
}

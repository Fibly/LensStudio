param([Parameter(Mandatory=$true)][string]$Executable, [string]$Output='validation/stability9/packaged-startup')
$ErrorActionPreference='Stop'
$studioRoot=Split-Path -Parent $PSScriptRoot
$studioExecutable=(Resolve-Path -LiteralPath $Executable).Path
$studioShaAlgorithm=[System.Security.Cryptography.SHA256]::Create()
try {$studioExecutableSha=[BitConverter]::ToString($studioShaAlgorithm.ComputeHash([System.IO.File]::ReadAllBytes($studioExecutable))).Replace('-','').ToLowerInvariant()} finally {$studioShaAlgorithm.Dispose()}
$studioOutput=[System.IO.Path]::GetFullPath((Join-Path $studioRoot $Output))
if (-not $studioOutput.StartsWith($studioRoot.TrimEnd('\')+'\',[System.StringComparison]::OrdinalIgnoreCase)) {throw 'Startup evidence must remain within the workspace'}
New-Item -ItemType Directory -Path $studioOutput -Force | Out-Null
$env:LOCALAPPDATA=Join-Path $studioOutput ('user-'+[Guid]::NewGuid().ToString('N'))
$env:LENSSTUDIO_SETTINGS_DIR=Join-Path $env:LOCALAPPDATA 'settings'
New-Item -ItemType Directory -Path $env:LENSSTUDIO_SETTINGS_DIR -Force | Out-Null
Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
Remove-Item Env:LENSSTUDIO_BACKEND -ErrorAction SilentlyContinue
$env:LENSSTUDIO_GRAPHICS='vulkan'
if (-not ('LensStudioOwnedWindows14' -as [type])) {
Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
public static class LensStudioOwnedWindows14 {
    private delegate bool Callback(IntPtr window, IntPtr data);
    [DllImport("user32.dll")] private static extern bool EnumWindows(Callback callback, IntPtr data);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetWindowText(IntPtr window, StringBuilder text, int count);
    [DllImport("user32.dll")] private static extern bool IsWindowEnabled(IntPtr window);
    [DllImport("user32.dll")] private static extern bool PostMessage(IntPtr window, uint message, IntPtr wparam, IntPtr lparam);
    public static string[] CloseWelcome(uint pid) {
        var closed=new List<string>();
        EnumWindows((window,data)=>{
            uint owner; GetWindowThreadProcessId(window,out owner);
            if(owner!=pid)return true;
            var title=new StringBuilder(512);GetWindowText(window,title,title.Capacity);
            if(title.ToString()=="Lens Studio workflow guide" && PostMessage(window,0x0010,IntPtr.Zero,IntPtr.Zero))closed.Add(title.ToString());
            return true;
        },IntPtr.Zero);
        return closed.ToArray();
    }
    public static bool CloseMain(uint pid) {
        bool closed=false;
        EnumWindows((window,data)=>{
            uint owner; GetWindowThreadProcessId(window,out owner);
            if(owner!=pid || !IsWindowEnabled(window))return true;
            var title=new StringBuilder(512);GetWindowText(window,title,title.Capacity);
            if(title.ToString()=="Lens Studio" || title.ToString().EndsWith(" - Lens Studio"))closed|=PostMessage(window,0x0010,IntPtr.Zero,IntPtr.Zero);
            return true;
        },IntPtr.Zero);
        return closed;
    }
}
'@
}
$studioRows=@()
foreach ($studioLaunchIndex in 0..1) {
    $studioBegin=Get-Date
    $studioParent=Start-Process -FilePath $studioExecutable -WindowStyle Hidden -PassThru
    $null=$studioParent.Handle
    $studioStartupDirectory=Join-Path $env:LOCALAPPDATA 'LensStudio/startup'
    $studioReady=$null
    while (((Get-Date)-$studioBegin).TotalSeconds -lt 80 -and -not $studioReady) {
        if (Test-Path -LiteralPath $studioStartupDirectory) {
            foreach ($studioFile in (Get-ChildItem -LiteralPath $studioStartupDirectory -Filter startup.json -Recurse -File)) {
                try {
                    $studioRecord=Get-Content -LiteralPath $studioFile.FullName -Raw | ConvertFrom-Json
                    if ($studioRecord.passed -and $studioRecord.started -ge ([DateTimeOffset]$studioBegin).ToUnixTimeSeconds()) {$studioReady=$studioRecord;break}
                } catch { }
            }
        }
        if (-not $studioReady) {Start-Sleep -Milliseconds 100}
    }
    if (-not $studioReady) {throw 'Owned packaged launch did not record a stable desktop within 80 seconds; preserve its logs'}
    if ($studioReady.desktop.build.files.executable -ne $studioExecutableSha) {throw 'Startup evidence does not identify the requested executable'}
    $studioWorker=Get-Process -Id $studioReady.worker_pid
    $null=$studioWorker.Handle
    if ($studioWorker.Path -ne $studioExecutable) {throw 'Ready worker does not belong to the requested executable'}
    # This PID comes only from the just-created supervisor's isolated diagnostics.
    $studioWelcomeClosed=@()
    $studioClosed=$false;$studioCloseDeadline=(Get-Date).AddSeconds(10)
    while (-not $studioClosed -and (Get-Date) -lt $studioCloseDeadline) {
        $studioWelcomeClosed+=@([LensStudioOwnedWindows14]::CloseWelcome($studioWorker.Id))
        $studioWorker.Refresh()
        $studioClosed=$studioWorker.CloseMainWindow()
        if (-not $studioClosed) {$studioClosed=[LensStudioOwnedWindows14]::CloseMain($studioWorker.Id)}
        if (-not $studioClosed) {Start-Sleep -Milliseconds 100}
    }
    if (-not $studioClosed) {throw 'Owned desktop did not accept its normal close request'}
    if (-not $studioWorker.WaitForExit(30000)) {throw 'Owned desktop did not drain resources on close'}
    if (-not $studioParent.WaitForExit(10000)) {throw 'Owned startup supervisor did not exit'}
    if ($studioParent.ExitCode -ne 0 -or $studioWorker.ExitCode -ne 0) {throw "Owned packaged launch exited unsuccessfully: supervisor=$($studioParent.ExitCode), desktop=$($studioWorker.ExitCode)"}
    $studioRows+=@{index=$studioLaunchIndex;parent_exit=$studioParent.ExitCode;worker_exit=$studioWorker.ExitCode;startup=$studioReady;welcome_dialogs_closed=$studioWelcomeClosed}
}
@{passed=$true;executable=$studioExecutable;executable_sha256=$studioExecutableSha;launches=$studioRows;scope='Two normal packaged cold/warm launches with isolated per-user files, actual graphics/compute helpers, first stable window and normal owned desktop close'} | ConvertTo-Json -Depth 40 | Set-Content -LiteralPath (Join-Path $studioOutput 'report.json') -Encoding utf8
Write-Output 'Normal packaged startup and resource drain passed twice.'

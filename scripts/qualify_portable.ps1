param([Parameter(Mandatory=$true)][string]$Root,[Parameter(Mandatory=$true)][string]$Output,[ValidateSet('offscreen','windows')][string]$Platform='offscreen')
$ErrorActionPreference='Stop'
$testerRoot=(Resolve-Path -LiteralPath $Root).Path
$testerOutput=[System.IO.Path]::GetFullPath($Output)
New-Item -ItemType Directory -Force -Path $testerOutput | Out-Null
$testerRuns=@()
foreach ($testerKind in @('runtime','ui','desktop')) {
foreach ($testerMode in @('cuda','cpu')) {
 $testerStart=[System.Diagnostics.ProcessStartInfo]::new()
 $testerStart.FileName=Join-Path $testerRoot 'LensStudio.exe'
 $testerStart.WorkingDirectory=$testerRoot
 $testerStart.UseShellExecute=$false
 $testerStart.CreateNoWindow=$true
 $testerStart.WindowStyle=[System.Diagnostics.ProcessWindowStyle]::Hidden
 $testerStart.Environment['PATH']=Join-Path $env:SystemRoot 'System32'
 $testerStart.Environment['QT_QPA_PLATFORM']=$Platform
 $testerStart.Environment['LOCALAPPDATA']=Join-Path $testerOutput 'probe-user-state'
 if ($testerMode -eq 'cpu') {$testerStart.ArgumentList.Add('--cpu')}
 $testerProbeOutput=Join-Path $testerOutput "$testerKind-$testerMode"
 if ($testerKind -eq 'desktop') {$testerStart.ArgumentList.Add('--smoke');$testerStart.ArgumentList.Add('--smoke-output');$testerStart.ArgumentList.Add((Join-Path $testerOutput "desktop-$testerMode.png"))}
 else {$testerStart.ArgumentList.Add($(if ($testerKind -eq 'ui') {'--ui-self-test'} else {'--self-test'}));$testerStart.ArgumentList.Add($testerProbeOutput)}
 $testerProcess=[System.Diagnostics.Process]::Start($testerStart);$testerPid=$testerProcess.Id
 $testerRecord=@{mode="$testerKind-$testerMode";pid=$testerPid;exit=$null;path='System32 only';platform=$Platform;status='running'}
 $testerRuns+=$testerRecord
 $testerRuns | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $testerOutput 'runs.json')
 $testerTimer=[System.Diagnostics.Stopwatch]::StartNew()
 try {
  while (-not $testerProcess.WaitForExit(5000)) {
   if ($testerTimer.Elapsed.TotalSeconds -gt 180) {$testerProcess.Kill($true);$testerProcess.WaitForExit(5000) | Out-Null;throw "Owned packaged probe $testerPid exceeded 180 seconds"}
  }
  $testerRecord.exit=$testerProcess.ExitCode;$testerRecord.status='finished'
  if ($testerProcess.ExitCode -ne 0) {throw "Packaged $testerKind $testerMode probe failed; inspect $testerProbeOutput"}
  if ($testerKind -eq 'desktop') {if (-not (Test-Path -LiteralPath (Join-Path $testerOutput "desktop-$testerMode.png"))) {throw 'Missing desktop capture'}}
  elseif ($testerKind -eq 'runtime') {
   $testerReport=Get-Content -LiteralPath (Join-Path $testerProbeOutput 'selftest.json') -Raw | ConvertFrom-Json
   if (-not $testerReport.passed) {throw 'Packaged renderer report did not pass'}
   if ($testerMode -eq 'cuda' -and ($testerReport.analysis_backend -ne 'CUDA' -or $testerReport.scene_backend -ne 'OptiX')) {throw 'CUDA/OptiX qualification fell back instead of using the GPU'}
  }
  else {
   $testerReport=Get-Content -LiteralPath (Join-Path $testerProbeOutput 'ui-selftest.json') -Raw | ConvertFrom-Json
   if (-not $testerReport.passed) {throw 'Packaged UI report did not pass'}
  }
 }
 finally {$testerRuns | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $testerOutput 'runs.json');$testerProcess.Dispose()}
 Write-Output "$testerKind $testerMode passed"
}
}
$testerRuns | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $testerOutput 'runs.json')
Write-Output 'Portable CPU/CUDA rendering, Qt UI, launch and relaunch passed with System32-only PATH'

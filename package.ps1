param([string]$Candidate, [string]$Evidence)
function Copy-StudioPackageDocumentation {
    param([Parameter(Mandatory)][string]$SourceRoot, [Parameter(Mandatory)][string]$PackageRoot)
    Copy-Item -LiteralPath (Join-Path $SourceRoot 'README.md') -Destination (Join-Path $PackageRoot 'README.md')
    $packageDocsSource = Join-Path $SourceRoot 'docs'
    $packageDocsTarget = Join-Path $PackageRoot 'docs'
    foreach ($packageDoc in Get-ChildItem -LiteralPath $packageDocsSource -File -Recurse) {
        $packageDocRelative = [IO.Path]::GetRelativePath($packageDocsSource, $packageDoc.FullName)
        if (($packageDocRelative -split '[\\/]') -contains 'plans') { continue }
        $packageDocTarget = Join-Path $packageDocsTarget $packageDocRelative
        New-Item -ItemType Directory -Path (Split-Path -Parent $packageDocTarget) -Force | Out-Null
        Copy-Item -LiteralPath $packageDoc.FullName -Destination $packageDocTarget
    }
    $packageGuide = [IO.File]::ReadAllText((Join-Path $packageDocsSource 'TESTER-QUICKSTART.md'))
    $packageGuide = [regex]::Replace($packageGuide, '\[([^\]]+)\]\(([^)]+)\)', {
        param($packageGuideMatch)
        $packageGuideUrl = $packageGuideMatch.Groups[2].Value
        if ($packageGuideUrl -match '^([a-z][a-z0-9+.-]*:|#|/)') { return $packageGuideMatch.Value }
        $packageGuideFile = [Uri]::UnescapeDataString(($packageGuideUrl -split '#', 2)[0])
        if (Test-Path -LiteralPath (Join-Path $packageDocsSource $packageGuideFile) -PathType Leaf) {
            return '[' + $packageGuideMatch.Groups[1].Value + '](docs/' + $packageGuideUrl + ')'
        }
        return $packageGuideMatch.Value
    })
    [IO.File]::WriteAllText((Join-Path $PackageRoot 'START-HERE.md'), $packageGuide)
}
if ($MyInvocation.InvocationName -eq '.') { return }
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'scripts/toolchain.ps1')
Set-Location -LiteralPath $studioToolRoot
if (-not $Candidate) {$Candidate="candidate-$($studioRelease.version)-$(Get-Date -Format yyyyMMdd-HHmmss)"}
if ($Candidate -notmatch '^[a-zA-Z0-9][a-zA-Z0-9._-]*$') {throw 'Candidate must be a directory name'}
$packagingOutput=Join-Path $studioToolRoot "dist/$Candidate"
$packagingWorkspace=$studioToolRoot.TrimEnd('\')+'\'
if (-not ([System.IO.Path]::GetFullPath($packagingOutput)).StartsWith($packagingWorkspace,[System.StringComparison]::OrdinalIgnoreCase)) {throw 'Candidate output must remain within the workspace'}
if (Test-Path -LiteralPath $packagingOutput) {throw 'Candidate already exists; select a fresh candidate to preserve prior builds'}
$packagingOriginalPath=$env:PATH
try {
    $env:PATH=($env:PATH -split ';' | Where-Object {$_ -notmatch '(?i)poppler'}) -join ';'
    & $studioPython -m PyInstaller --noconfirm --distpath $packagingOutput --workpath ".build-tmp/pyinstaller-$Candidate" LensStudio.spec
    if ($LASTEXITCODE) {throw 'PyInstaller failed'}
} finally {$env:PATH=$packagingOriginalPath}
$packagingApp=Join-Path $packagingOutput 'LensStudio'
Copy-StudioPackageDocumentation -SourceRoot $studioToolRoot -PackageRoot $packagingApp
foreach ($file in 'LICENSE','COPYING.LESSER','NOTICE.md','licenses') {
    Copy-Item -LiteralPath $file -Destination $packagingApp -Recurse
}
if (Get-ChildItem -LiteralPath $packagingApp -File -Recurse -Filter '*virtualkeyboard*.dll') {
    throw 'Unexpected Qt Virtual Keyboard dependency in the Windows build.'
}
& $studioPython scripts/package_source.py (Join-Path $packagingApp 'source/LensStudio-source.zip')
if ($LASTEXITCODE) {throw 'Source packaging failed'}
Copy-Item -LiteralPath examples -Destination (Join-Path $packagingApp 'examples') -Recurse
$cudaRoot = Split-Path -Parent (Split-Path -Parent (Find-StudioCuda))
$optixRoot = Split-Path -Parent (Find-StudioOptix)
& $studioPython scripts/collect_notices.py (Join-Path $packagingApp 'third-party-notices') $cudaRoot $optixRoot
if ($LASTEXITCODE) {throw 'Notice collection failed'}
& $studioPython scripts/package_bridge.py --output (Join-Path $packagingApp 'lens_studio_bridge.zip')
if ($LASTEXITCODE) {throw 'Bridge packaging failed'}
$releaseArguments=@('scripts/release.py','--output',(Join-Path $packagingApp 'release-manifest.json'),'--package',$packagingApp)
if ($Evidence) {$releaseArguments+=@('--proofs',$Evidence)}
& $studioPython @releaseArguments
if ($LASTEXITCODE) {throw 'Release manifest generation failed'}
Write-Output "Candidate built: $packagingApp. Qualification status is recorded in release-manifest.json."

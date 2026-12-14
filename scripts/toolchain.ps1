$ErrorActionPreference='Stop'
$studioToolRoot=[System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$studioPython=Join-Path $studioToolRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $studioPython)) {throw 'Create the CPython 3.13 environment and install requirements.lock first'}
$studioRelease=Get-Content -LiteralPath (Join-Path $studioToolRoot 'studio/assets/release.json') -Raw | ConvertFrom-Json
function Find-StudioCuda {
    if ($env:CUDA_PATH -and (Test-Path -LiteralPath (Join-Path $env:CUDA_PATH 'bin/nvcc.exe'))) {return Join-Path $env:CUDA_PATH 'bin/nvcc.exe'}
    $cudaCommand=Get-Command nvcc -ErrorAction SilentlyContinue
    if ($cudaCommand) {return $cudaCommand.Source}
    $cudaCandidate=Get-ChildItem -Path "$env:ProgramFiles/NVIDIA GPU Computing Toolkit/CUDA/v*/bin/nvcc.exe" -ErrorAction SilentlyContinue | Sort-Object { [version]$_.Directory.Parent.Name.TrimStart('v') } -Descending | Select-Object -First 1
    if (-not $cudaCandidate) {throw 'CUDA compiler unavailable; set CUDA_PATH to a supported toolkit'}
    return $cudaCandidate.FullName
}
function Find-StudioMsvc {
    param([switch]$Cuda)
    $vswherePath=Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
    if (-not (Test-Path -LiteralPath $vswherePath)) {throw 'Visual Studio C++ build tools unavailable'}
    $vsArguments=@('-latest','-products','*','-requires','Microsoft.VisualStudio.Component.VC.Tools.x86.x64','-property','installationPath')
    if ($Cuda) {$vsArguments=@('-latest','-version','[17.0,18.0)','-products','*','-requires','Microsoft.VisualStudio.Component.VC.Tools.x86.x64','-property','installationPath')}
    $vsInstallation=(& $vswherePath @vsArguments).Trim()
    if (-not $vsInstallation) {throw 'A CUDA-compatible Visual Studio 2022 C++ toolchain is required'}
    $compilerCandidate=Get-ChildItem -Path (Join-Path $vsInstallation 'VC/Tools/MSVC/*/bin/Hostx64/x64/cl.exe') | Sort-Object { [version]$_.Directory.Parent.Parent.Parent.Name } -Descending | Select-Object -First 1
    if (-not $compilerCandidate) {throw 'MSVC x64 compiler unavailable'}
    return $compilerCandidate.DirectoryName
}
function Find-StudioOptix {
    if ($env:OPTIX_ROOT -and (Test-Path -LiteralPath (Join-Path $env:OPTIX_ROOT 'include/optix.h'))) {return Join-Path $env:OPTIX_ROOT 'include'}
    $optixCandidate=Get-ChildItem -Path "$env:ProgramData/NVIDIA Corporation/OptiX SDK */include/optix.h" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
    if (-not $optixCandidate) {throw 'OptiX SDK unavailable; set OPTIX_ROOT'}
    return $optixCandidate.DirectoryName
}

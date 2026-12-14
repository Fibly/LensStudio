param([switch]$Development)
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'scripts/toolchain.ps1')
Set-Location -LiteralPath $PSScriptRoot
& ./.venv/Scripts/python.exe scripts/generate_optical_layout.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
$studioCompiler=Find-StudioMsvc -Cuda
$studioOptix=Find-StudioOptix
$studioNvcc=Find-StudioCuda
$studioArchitectures=@($studioRelease.cuda_architectures | ForEach-Object {"-gencode=arch=compute_$_,code=sm_$_"})+"-gencode=arch=compute_$($studioRelease.forward_ptx),code=compute_$($studioRelease.forward_ptx)"
if ($Development) {$studioArchitectures=@('-gencode=arch=compute_86,code=sm_86')}
$studioNativeOut=Join-Path $PSScriptRoot ('.build-tmp/native-gpu/'+[Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $studioNativeOut -Force | Out-Null
& $studioNvcc -shared -O3 -std=c++17 @studioArchitectures -ccbin $studioCompiler "-I$studioOptix" native/gpu.cu native/scene.cu -lcuda -o (Join-Path $studioNativeOut 'lens_gpu.dll')
if ($LASTEXITCODE) { exit $LASTEXITCODE }
& $studioNvcc --ptx -O3 -std=c++17 -arch=compute_75 -ccbin $studioCompiler "-I$studioOptix" native/query.cu -o (Join-Path $studioNativeOut 'query.ptx')
if ($LASTEXITCODE) { exit $LASTEXITCODE }
$studioAbi=(& ./.venv/Scripts/python.exe -c 'from studio.optical_layout import ABI_VERSION;print(ABI_VERSION)').Trim()
$studioPtx=Join-Path $studioNativeOut 'query.ptx'
$shader=[System.IO.File]::ReadAllText($studioPtx) -replace '(?m)[ \t]+(?=\r?$)',''
[System.IO.File]::WriteAllText($studioPtx, $shader + "`n// LensStudio ABI $studioAbi device-frame-v1`n", [System.Text.Encoding]::ASCII)
& $studioNvcc -shared -O3 -std=c++17 @studioArchitectures -ccbin $studioCompiler "-I$studioOptix" native/scene.cu -lcuda -o (Join-Path $studioNativeOut 'lens_scene.dll')
if ($LASTEXITCODE) { exit $LASTEXITCODE }
foreach ($studioNativeFile in @('lens_gpu.dll','lens_scene.dll','query.ptx')) {
    Copy-Item -LiteralPath (Join-Path $studioNativeOut $studioNativeFile) -Destination (Join-Path $PSScriptRoot "studio/$studioNativeFile") -Force
}

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'scripts/toolchain.ps1')
$studioRoot = $PSScriptRoot
Set-Location -LiteralPath $studioRoot
& $studioPython scripts/build_shaders.py
if ($LASTEXITCODE) { exit $LASTEXITCODE }
cmake -S . -B build -A x64 "-DPython_EXECUTABLE=$studioPython"
if ($LASTEXITCODE) { exit $LASTEXITCODE }
cmake --build build --config Release
exit $LASTEXITCODE

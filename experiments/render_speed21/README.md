# Inactive rendering experiments

The production native renderer remains unchanged. The later integration was
rejected for runtime overhead; see [the follow-up](../../docs/field-sampling21-results.md)
and the [archived integration](integration21/README.md). See
[`docs/render-speed21-results.md`](../../docs/render-speed21-results.md) for
measured results and remaining qualification gates. Fusion was rejected; guarded
conditional pupil inversion is promising but not admitted.

From the repository root, prepare one isolated source directory:

```powershell
./.venv/Scripts/python.exe scripts/prepare_render_speed21.py `
  --output validation/render-speed21/reproduction --technique fusion

# Alternatively: --technique conditional, optionally --clamp-endpoints.
```

Start StorageGuard before builds/campaigns, or coordinate with its current owner.
Use the existing toolchain discovery and a unique output DLL; do not replace
`studio/lens_gpu.dll`. Example development build for the fusion source:

```powershell
. ./scripts/toolchain.ps1
$renderCompiler = Find-StudioMsvc -Cuda
$renderNvcc = Find-StudioCuda
$renderOptix = Find-StudioOptix
$renderOut = Join-Path (Get-Location) 'validation/render-speed21/reproduction'
& $renderNvcc -shared -O3 -std=c++17 `
  '-gencode=arch=compute_86,code=sm_86' -ccbin $renderCompiler `
  "-I$renderOptix" '-Inative' `
  (Join-Path $renderOut 'gpu_fused.cu') native/scene.cu -lcuda `
  -o (Join-Path $renderOut 'lens_gpu_experiment.dll')
```

For conditional inversion, use the generated `gpu_conditional.cu`; its private
header stays beside it. This is a standalone analytical-render research mode,
not integrated CPU/OptiX support. `--clamp-endpoints` creates the hardened variant;
the original GPU image timings used the unclamped variant.

```powershell
./.venv/Scripts/python.exe scripts/benchmark_render_speed21.py `
  --candidate-dll validation/render-speed21/reproduction/lens_gpu_experiment.dll `
  --output validation/render-speed21/reproduction-timing --validate --pairs 16

# For a conditional candidate, baseline mode first (above), then quality:
./.venv/Scripts/python.exe scripts/benchmark_pupil_warp21.py `
  --candidate-dll validation/render-speed21/reproduction/lens_gpu_experiment.dll `
  --references .build-tmp/sampling21/full-default-size `
  --baseline-dll studio/lens_gpu.dll `
  --output validation/render-speed21/reproduction-quality `
  --guarded --guard-only --prefix 96
```

The quality probe requires the saved sampling21 dense references and their
`results.json`. It uses exact saved scene inputs, and never recreates them from
possibly changed presets. If that bulk evidence is retired, regenerate fresh
independent dense references before comparing quality. The old candidate patch
in `experiments/sampling21` is not needed for this new experiment.

Host proof of the exact conditional block:

```powershell
& $renderNvcc -shared -O3 -std=c++17 -ccbin $renderCompiler `
  (Join-Path $renderOut 'warp_cpu.cpp') -o (Join-Path $renderOut 'warp_cpu.dll')
./.venv/Scripts/python.exe scripts/probe_pupil_warp21.py `
  --library validation/render-speed21/reproduction/warp_cpu.dll `
  --output validation/render-speed21/reproduction/cpu-proof.json `
  --require-unit-square
```

The last command is expected to reject adversarial boundaries in the original
unclamped experiment. Prepare with `--clamp-endpoints` for the corrected host
mapping. Neither host proof nor the saved screen promotes a production sampler.
Production integration must preserve the fixed 96-sample prefix and qualify the
actual Python/CUDA/OptiX mapping, cancellation, state isolation and images.

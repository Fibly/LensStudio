# Rejected full-frame sampling candidates

The October 21 experiment retained the existing production R2 sampler. See
[`docs/sampling21-results.md`](../../docs/sampling21-results.md) for measurements.
Nothing in this directory activates a different production sampler.

`candidates.patch` preserves matching Python/CUDA implementations of
per-wavelength R2, fast Owen-scrambled 2D Sobol and an R2-prefix/Sobol variant.
The Sobol implementation follows PBRT's hash-based FastOwenScrambler; it is not
SciPy's LMS+shift implementation or a full nested Owen tree. The patch includes
a context setter and paired CUDA/OptiX launch-parameter changes. Existing calls
still default to R2. `identities.json` records baseline and candidate source and
native SHA-256 identities. All ten restored production files match baseline.

The patch applies to the exact preserved working state, which includes earlier
uncommitted fixes. For a future reproduction, first preserve current work and
check compatibility:

```powershell
git apply --check experiments/sampling21/candidates.patch
git apply experiments/sampling21/candidates.patch
& ./build-gpu.ps1 -Development
& ./.venv/Scripts/python.exe -m pytest experiments/sampling21/test_candidates.py -q
```

Rebuild all paired native outputs together; the saved development binaries
target the tested RTX 3090 (sm_86). The tests require candidate native support.
`qualify.py` explicitly fails on the retained production renderer instead of
silently measuring R2 under candidate names.

```powershell
& ./.venv/Scripts/python.exe experiments/sampling21/qualify.py `
  --output .build-tmp/sampling21/reproduction

& ./.venv/Scripts/python.exe experiments/sampling21/qualify.py `
  --output .build-tmp/sampling21/reproduction-default-size `
  --width 640 --height 427 --reference-per-band 2048 `
  --case singlet_chart --case gauss_chart --case gauss_bokeh `
  --method r2 --method per_band --method sobol --method guard32
```

The archived 96 × 64 screen used seeds 0, 1 and 2. The current harness uses the
normal-size campaign seeds 0, 2654435769 and 2246822507 for both resolutions;
the screen is therefore a new replication rather than an identical rerun.
Every snapshot integrates the full frame at 3, 24, 96, 384, 768 or 1026 total
samples. Two separate dense references supply the error estimate. The guarded
early-frame check requires exact equality with matching-seed R2 through 96
samples. Timing excludes the shared importance-pilot preparation.

Original local evidence is in `.build-tmp/sampling21/full-frames/` and
`.build-tmp/sampling21/full-default-size/`. This directory holds source artifacts,
not a promoted renderer or a replacement portable package.

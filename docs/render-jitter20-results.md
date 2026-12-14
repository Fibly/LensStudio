# Rendering and Jitter progress, October 20, 2026

This pass improves Reference preparation and local GP inference, and fixes search
paths that could repeatedly return the starting design. Physical transport,
sampling, manufacturing limits, conventional exploration and independent CPU
validation remain in place. No pretrained family has been admitted.

## Changes

- Material choices receive categorical mutations across their complete allowed
  list. Small continuous steps previously rounded back to the same glass: every
  material-only regression with seeds 0, 7 and 42 stayed at the starting design.
- A collapsed differential-evolution proposal gets a fresh step. A proposal that
  still leaves all selected inputs unchanged is rejected instead of being counted
  as a successful optical evaluation.
- If local guidance selects an invalid candidate, search tries the existing
  conventional proposals and other local alternatives. Their materialization
  cost counts toward the guidance overhead budget.
- Invalid structural and least-squares proposals are recorded as rejections.
  An invalid least-squares step previously could terminate the whole run.
- An unchanged or equal-merit result no longer claims a verified improvement.
  The workbench identifies the verified starting design and reports that no
  improvement was verified.
- Reference batches prepare one private project and share validation, thermal
  state, positions and surface frames across wavelengths using `packed_bands()`.
  Adaptive sampling reuses those same packed surfaces. GPU state is still
  restored per sample, preserving the interactive handoff.
- GP posterior uncertainty uses one triangular solve instead of two. The
  posterior formula, mean, uncertainty model and acquisition rule are unchanged.

## Reference and GP measurements

Interleaved A/B against copies of the pre-change Python sources; the same native
libraries and RTX 3090, driver 617.42. Reference measurements use 12 warm pairs,
640 by 427 pixels, six samples, and the complete adaptive proposal. Native
transport was not rebuilt in this pass.

| Workload | Before median | After median | Ratio |
| --- | ---: | ---: | ---: |
| Studio singlet Reference batch | 7.58 ms | 7.04 ms | 1.077x |
| Zoom study Reference batch | 11.48 ms | 11.62 ms | 0.988x |
| Double Gauss Reference batch | 24.05 ms | 23.06 ms | 1.043x |
| Double Gauss, polarization enabled | 96.69 ms | 96.20 ms | 1.005x |
| GP prediction, 96 observations, 23 variables, 32 proposals | 0.302 ms | 0.178 ms | 1.696x |

Every Reference pixel was bit-identical across all 48 pairs, and all ray counts
matched. GP means were identical; maximum uncertainty difference was 2.22e-16.
Independent dense-covariance tests also cover duplicate training points. The
Reference improvement is measurable on the singlet and unweighted Double Gauss;
the zoom and weighted case are effectively unchanged in this small timing set.
The GP microbenchmark does not establish an end-to-end search speedup.

Raw timings, source and DLL hashes, and representative images are retained under
`.build-tmp/render-jitter20/benchmark/`. Final search measurements are retained
separately under `.build-tmp/render-jitter20/final-search/`.

## Search measurements and verification

All three material-only comparisons reached verified merit 0 from 134.864594;
all three baselines returned the unchanged glass. These runs made seven physical
measurements instead of four. That additional work is necessary to discover and
independently validate the improved material.

The continuous Double Gauss comparisons retained 102 to 105 distinct measured
designs in each bounded Balanced run. Every result changed the design and passed
the existing CPU validation and convergence checks.

| Seed | Before verified merit | After verified merit | Before time | After time |
| --- | ---: | ---: | ---: | ---: |
| 0 | 77.560418 | 77.560418 | 31.89 s | 30.77 s |
| 7 | 49.473035 | 49.473035 | 34.40 s | 34.44 s |
| 42 | 47.646344 | 47.860817 | 34.42 s | 34.42 s |

The median merit is unchanged. Seed 42 is 0.45% worse in the final comparison;
timing-controlled guidance can change the trajectory even at the same evaluation
count. This is not evidence of a general search-quality or wall-time speedup.
Quick also improved in each final run, but conservative validation reservation
limited exploration; the first baseline returned without a search proposal.
That startup/reservation effect prevents a fair Quick speedup claim.

The final production sources passed 186 affected tests, Ruff and configured mypy
(19 source files). The tests include real material-only optimization with guidance
off and unadmitted guidance on, invalid local alternatives, unchanged choices,
invalid bounded least-squares steps, clear workbench outcomes, thermal/spectral
Reference parity, cancellation, independent CPU proofs and sampling convergence.
The new behavioral regressions were observed failing before their fixes.

Sampling alternatives and the separate numerical screening experiment are
documented in [sampling-research20.md](sampling-research20.md).

## Reproduction

Before editing, copy the three source files to a baseline directory. With the
same native libraries and no competing owned benchmark, run:

```powershell
$env:TEMP = Join-Path (Get-Location) '.build-tmp/render-jitter20/tmp'
$env:TMP = $env:TEMP
& ./.venv/Scripts/python.exe scripts/benchmark_render_jitter20.py `
  --baseline-dir .build-tmp/render-jitter20/baseline `
  --output .build-tmp/render-jitter20/benchmark
```

The script isolates the application profile, alternates execution order, records
candidate movement and verified merit, and fails if Reference pixels or ray
diagnostics differ. Quick uses 64 evaluations and 15 seconds. The bounded
Balanced comparison uses 128 evaluations and 60 seconds; it is not a qualification
of the full 256-evaluation preset. All final acceptance measurements use the
original CPU pupil-validation and convergence checks.

## Scope

This is source and local-runtime evidence. The installed portable package has not
been replaced. Pretrained-model admission, scientific qualification, full desktop
performance, additional hardware and clean-machine release gates remain separate.

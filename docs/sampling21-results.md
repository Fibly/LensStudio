# Full-frame sampling qualification, October 21, 2026

**Keep the existing R2 sampler.** Per-wavelength R2 and fast Owen-scrambled
Sobol improve some images and sample budgets, but neither passes the combined
accuracy, speed and early-preview requirements. A protected R2 prefix preserves
early pixels exactly, then loses accuracy on the singlet and bokeh at the normal
final budget. Factory sample counts remain unchanged.

All seven production source files involved in the experiment and all three
native binaries were restored byte for byte to the preserved dirty baseline.
Earlier rendering, Jitter and surrogate changes remain in place. Candidate code
and its tests are saved outside the production paths in
[`experiments/sampling21`](../experiments/sampling21/README.md).

## Measurements

The actual CUDA/OptiX renderer ran on the RTX 3090, driver 617.42. The experimental
development build targeted sm_86. Every quality measurement covers the complete
sensor image in linear RGB, including all three wavelength bands.

- Screening: eight scenes at 96 × 64, five methods, three trials each.
- Normal preview size: singlet chart, Double Gauss chart and Double Gauss bokeh
  at 640 × 427, four methods, three trials each.
- Total: 156 progressive whole-frame trials and 22 dense reference renders.
  Each trial has snapshots at 3, 24, 96, 384, 768 and 1026 total samples.
- Two independently scrambled dense references per scene: 4096 samples per
  wavelength per replica for screening; 2048 at normal preview size.
- The default request of 1024 samples rounds to 1026 for a complete three-band
  cycle. The comparison includes this actual budget and power-of-two per-band
  budgets; sample counts were not changed to favor a candidate.

The eight scenes cover focused singlet and Double Gauss charts, an anamorphic
lens, defocus, bright bokeh, a decentered/clipped pupil, polarization weighting
and an imported two-triangle colored mesh through the existing OptiX path.
Transport, pupil support, mixture PDFs, importance preparation and spectral
normalization are shared. Each trial uses the same deterministic completed
importance-pilot procedure before timing render work.

The initial screen used trial seeds 0, 1 and 2. Those XOR scrambles are closely
related; the normal-size follow-up uses 0, 2654435769 and 2246822507. Reference
seeds are 131071 and 524287. This is a bounded engineering comparison, not a
statistical claim over arbitrary lenses or noise patterns.

## Normal-size accuracy

Entries are mean whole-frame relative RMSE divided by the current R2 result.
Below 1 is better. At 1026 samples, baseline relative RMSE is 0.019695 for the
singlet, 0.017527 for the Gauss chart and 0.027407 for bokeh.

| Candidate | Singlet, 96 samples | Gauss, 96 | Bokeh, 96 | Singlet, 1026 | Gauss, 1026 | Bokeh, 1026 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Per-wavelength R2 | 1.193 | 1.093 | 0.989 | 1.148 | 0.888 | 0.858 |
| Scrambled Sobol | 1.068 | 1.057 | 1.048 | 1.000 | 0.944 | 1.048 |
| R2 first 32 per band, then Sobol | 1.000 | 1.000 | 1.000 | 1.040 | 0.997 | 1.115 |

![Full-frame error relative to the current R2 sampler](images/sampling21-convergence.png)

Per-wavelength R2 reduces final Gauss error by 11.2% and bokeh error by 14.2%,
but increases singlet error by 14.8% and hurts several low-sample previews.
Scrambled Sobol helps at 128 and 256 samples per band, but its arbitrary
342-sample prefix does not retain those gains across scenes. It also increases
early error. Protecting the first 32 samples per band keeps all tested early
frames through 96 total samples bit-identical, but increases final bokeh error
by 11.5% and singlet error by 4.0%.

The estimated relative RMSE of the mean reference itself is 0.003547, 0.002546
and 0.004187 respectively. Error ratios use the raw MSE against that reference;
the raw record also includes reference-noise-corrected MSE. These references
use the Sobol family, so this experiment does not establish that family's
superiority using a sampler-independent ground truth. The clear regressions
are sufficient to reject a global replacement.

## Eight-scene screen

Mean RMSE ratios at 1026 total samples:

| Scene | Per-wavelength R2 | Sobol | R2 prefix 32 | R2 prefix 128 |
| --- | ---: | ---: | ---: | ---: |
| Singlet chart | 1.153 | 0.996 | 1.036 | 1.242 |
| Double Gauss chart | 0.877 | 0.935 | 0.984 | 1.272 |
| Anamorphic chart | 1.131 | 0.986 | 1.013 | 1.145 |
| Defocus | 0.962 | 0.978 | 1.032 | 1.291 |
| Bokeh | 0.828 | 1.066 | 1.125 | 1.581 |
| Clipped pupil | 0.863 | 0.920 | 0.971 | 1.270 |
| Polarization | 0.877 | 0.936 | 0.984 | 1.272 |
| Imported mesh | 0.928 | 0.943 | 0.995 | 1.319 |

A longer protected prefix performs worse at the final budget and was rejected
before the normal-size campaign. No scene-specific sampler switch was added.

## Timing

Median elapsed seconds to 1026 samples at 640 × 427. This includes native draws,
readback and trial accumulation; importance preparation is outside the timed
interval. Methods alternate execution order between trials.

| Method | Singlet | Double Gauss | Bokeh |
| --- | ---: | ---: | ---: |
| Current R2 | 0.917 | 4.524 | 3.666 |
| Per-wavelength R2 | 0.916 | 3.914 | 3.665 |
| Scrambled Sobol | 0.909 | 4.012 | 3.649 |
| R2 prefix 32, then Sobol | 0.923 | 4.912 | 3.649 |

The Gauss timings vary substantially across trials on the shared desktop GPU;
R2 itself ranges from 4.183 to 4.924 seconds. Singlet and bokeh do not show a
material final-budget speed gain. Some middle budgets have lower error for the
same ray count, but the preview and final-error regressions already fail the
acceptance gate. No general speedup or reduction in required samples is claimed.

## Regression evidence and disposition

- Candidate coordinate and renderer checks passed before restoration: published
  Sobol vectors, power-of-two axis stratification, deterministic tiles, matching
  CPU/CUDA directions and PDF weights, spectral partial batches and sampling
  state isolation. The candidate test run plus renderer checks passed 29 tests.
- Guarded early frames were checked bit for bit against matching-seed R2 during
  both whole-frame campaigns. All recorded metrics and saved raw dense
  references are finite. Normal-size final channel-energy errors remain below
  0.08% in these scenes; total energy alone does not predict image accuracy.
- Experimental R2 matched the original binary bit for bit on 640 × 427 singlet
  and Gauss frames, both at start 0/count 24 and start 96/count 6.
- After restoring the original native files, **192 affected tests passed in
  72.43 seconds**, covering Jitter, renderer, reference cones/flare, defaults,
  fast previews, physical models and prior integration findings.
- New continuous Jitter regression checks seeds 0, 7 and 42 with guidance on and
  off. Each search must change a radius, lower independently CPU-verified merit,
  converge at the denser validation grid and leave the input unchanged. Existing
  categorical/material movement checks also pass. One measured run changed
  55.0 to 54.249816 mm and reduced verified merit from 5.091566 to 4.824251.
- Scoped Ruff checks pass; configured mypy passes all 19 files. A broader lint
  check reports 62 existing findings outside the checked changed files, recorded
  separately. `git diff --check` and the saved patch's dry-run application pass.

This pass makes no further ML tuning or model-admission changes. The retained
R2 renderer preserves existing low-sample previews. The portable package was
not replaced, and this development experiment is not release or clean-machine
qualification.

Local evidence is under `.build-tmp/sampling21/`: `full-frames/results.json`,
`full-default-size/results.json`, `summary.json`, representative PNGs, raw
reference arrays, `baseline-parity.json`, `verification.json` and
`unrelated-lint.json`. Source and native identities are also saved in the
experiment directory. See [the earlier research](sampling-research20.md) for
subsequent PMJ, blue-noise and proposal-quality investigations.

# Rendering redesign prototype, October 26-27, 2026

The staged redesign is implemented as experimental APIs and audit commands.
It shares transport work, adds full-domain signed corrections, supports finite
luminous discs, and removes repeated host image reductions and cone geometry.
Production fixes reject off-sensor point deposits and invalid enabled physical
data. The experimental estimators remain unqualified: neither regular physical
accuracy nor Fast's near-one-to-one requirement follows from these measurements.

## Implemented

`scripts/audit_render_accuracy.py` compares Fast, refined Fast and regular flare
with full-domain point integration through the same optical transport. It
records each reflection path, regional and total irradiance, centroids, spatial
differences, reference uncertainty and unresolved numerical outcomes. The point
reference independently checks integration; it is not independent optical truth.

Lens cases compare Fast with regular integration. Their consecutive R2 batch
statistics are diagnostic estimates, not calibrated confidence intervals.
Half-split image differences indicate noise; they are not rigorous error bounds.
No fidelity threshold is applied automatically.

The resumed audit places reference Sobol scrambles in a separate seed namespace
from regular flare passes. It also reports both plane power (including
off-sensor transport) and sensor power for mesh classes. The all-valid mesh's
sensor power is measured with actual triangle/pixel clipping, including triangles
that cross the sensor border. Analytic regressions cover replay, distinct
scrambles, and a shifted disk whose plane power is one and sensor power is one
half. Older pilot outputs below retain their original audit identity; their
regular/reference sample overlap prevents treating their z-scores as independent.

Accuracy and timing are separate commands. Source, native binary, device,
runtime and input identities bind resumable units. Output is bounded, including
the JSON reports. Restarting with different code requires another output
directory. Completed units survive an interrupted or output-limited run.

`studio/render.py` now rejects off-sensor points before integer binning. The old
conversion mapped continuous column -0.4 to integer zero, depositing full power
for a ray outside the sensor. The fix covers both point-flare entry points,
retains the pixel-domain convention and radiometric weights, and handles even
maximum finite coordinates without overflow. Reconstructed images retain their
existing estimator; their point-derived path diagnostics receive the correction.

## CUDA accuracy pilot

Evidence: `validation/render-redesign26/cuda-pilot/summary.json` and its
`manifest.json`, resumable `units/` and representative linear `images/`.

The RTX 3090 with driver 617.42 ran eight bundled cases at a 160-pixel long edge.
Both Double Gauss flare cases include all 66 order-2 paths. Each point reference
uses 8,192 points per band/path in four independently scrambled Sobol replicates.
Regular flare uses 16 passes of 2,048 rays; lens cases use 1,536 regular samples.
There were no unresolved point outcomes in the flare cases. The accuracy run
took 117 seconds and retained approximately 90 MB before timing/QA artifacts.

The table reports RGB ranges of integrated irradiance deficit against the point
reference. The same spectrum, sensor domain and linear units are used throughout.

| Case | Fast, grid 33 | Refined Fast | Regular |
| --- | ---: | ---: | ---: |
| Double Gauss | 3.48-3.55% | 0.43-0.45% | 0.58-0.59% |
| Decentered, oblique Double Gauss | 9.56-9.72% | 1.22-1.31% | 1.65-1.76% |

Point-energy replicate errors are much smaller than these deficits. Spatial
references are less settled: their raw image noise indicators are about 9.7%
for Gauss and 42% for clipped Gauss, and about 95% for the singlet flare. Their
raw L1 image differences cannot be read directly as reconstruction bias or used
to accept shape fidelity. Smoothing is an additional diagnostic only.

The earlier analytic circular-stop check has exactly known transmitted power
0.25. Production mesh/raster integration returns 0.167415 at grid17/refinement0,
0.206192 at grid33/refinement0, 0.245641 at grid65/refinement2 and 0.248972 at
grid129/refinement3. These demonstrate boundary loss independently of reference
image noise. They use analytic transport and do not qualify an optical model.

The lens pilot records Fast/regular normalized L1 differences of 4.31% for the
singlet, 7.56% for Gauss, 8.27% for clipped Gauss, 132% for bokeh and 4.83% for
the rotated anamorphic study. Corresponding regular half-split noise indicators
are 1.89%, 3.18%, 3.18%, 57.8% and 2.97%. In particular, the bokeh reference needs
more integration before a precise spatial-error claim. Separate autofocus
baselines have different framing and are not interchangeable with this matrix.

The corrected flare rerun is preserved separately under `corrected-pilot/` with
its own manifest and source identity. It reuses no old units. Its 66-path energy
deficits are 3.46-3.53% / 0.408-0.423% / 0.563-0.566% for Gauss Fast / refined
Fast / regular, and 9.50-9.74% / 1.23-1.27% / 1.66-1.70% for clipped Gauss.
There are no unknown point outcomes. Grid-33 classes discarded by the raster
contain 3.44-3.52% of Gauss sensor power and 9.49-9.72% of clipped Gauss sensor
power. The all-valid interpolation difference is smaller, within about 0.03%
of total sensor power in these two cases. Those observations motivate a boundary
correction, but do not certify hidden topology or shape accuracy. Details are in
`corrected-pilot/diagnostic-summary.json`. The run stopped safely at its initial
64 MiB output bound, then resumed only missing units under a 128 MiB bound;
completed data was preserved. Retained output is approximately 76 MB.

## Timing and frame QA

The separate timing run completed with three repeats per mode in prepared
processes. GPU creation and UI presentation are excluded; unchanged-cache calls
are recorded separately. Median changed-frame costs at 160 pixels are:

| Case | Fast | Refined Fast | Regular |
| --- | ---: | ---: | ---: |
| Double Gauss flare | 8.52 ms | 323.39 ms | 14,281.47 ms |
| Clipped Double Gauss flare | 3.40 ms | 121.66 ms | 12,395.44 ms |
| Double Gauss chart | 14.04 ms | — | 736.03 ms |
| Double Gauss bokeh | 18.71 ms | — | 736.80 ms |

Evidence is in `cuda-pilot/timing/`. Different modes have different integration
budgets, so these costs do not establish a redesign speedup at matched accuracy.
They describe a shared host and only three repeats. Audit-only seed/class fixes
do not change the timing path; the retained timing records keep their original
source identity.

Actual all-path Fast and refined Fast frames for singlet, Gauss and clipped
Gauss agree with the sum of per-path audit frames at the existing comparison
tolerances. One full clipped-Gauss regular pass also agrees with its per-path
sum. The largest absolute difference is 1.63e-9. These checks validate audit
assembly, not optical fidelity. See `cuda-pilot/frame-qa.json`.

Common-exposure lens and flare comparison images were inspected. Coarse Fast
flare shows clipped-edge stair steps; Fast bokeh shows sparse pupil dots where
regular integration fills the blurred disc. These image comparisons do not
qualify packaged-application performance.

A subsequent isolated desktop walkthrough used CPU optical transport and CPU
presentation at 1500x960 and 1000x720. Enabling Absorption with missing Glass
data stops Fast and Final rendering, retains the last displayed image, and
disables saving a current result. Undo restores rendering. The error text wraps
readably in the constrained window. Relevant source/native hashes did not change
during the walkthroughs; state histories are under `desktop-large/` and
`desktop-constrained/`. The walkthrough also exposed horizontal clipping in the
embedded physical-model editor and an active-looking Final progress strip after
failure. These were repaired and rechecked below. This is source-runtime
evidence, not packaged, Vulkan/CUDA presentation or clean-machine acceptance.

## Validation and decision

Initial audit verification: all 79 affected point-binning, flare, reference and integration checks pass,
including the GPU test, with RuntimeWarnings promoted to errors. Scoped Ruff and
whitespace checks pass. The seven original defect regressions and five additional
extreme-coordinate cases were observed failing before their respective repairs.
The two resumed audit regressions also failed before their repairs. The current
verification record is `validation/render-redesign26/resume-tests.xml`.

The first renderer prototype should recover dropped boundary energy while
retaining full-domain support and independently checking hidden openings and
obstructions. Sparse edge tests cannot prove topology. A residual/control-variate
approach remains an experiment: its density, signed contributions, uncertainty
and convergence would need explicit proof and measurement before promotion.

Current regular flare also has integration bias, so matching it alone cannot
qualify the physics. Keep analytic and independently implemented transport checks
separate from integration comparisons. No new default, package, release-ready
claim or desktop interaction-performance qualification follows from this audit.

## Strict rendering and prototype implementation, October 27

`render_project` validates enabled physical data before rendering. Missing or
out-of-range data raises a named `ModelDataError` with the model and a remedy;
image rendering never switches the effect off. This covers regular and Fast
lens rendering, physical flare, bokeh bundles, imported scenes, inspection and
export. The audit also uses this strict preparation. Schematic layout alone
retains the explicit lenient preview. Valid enabled models retain their normal
backend fallback.

Actual CUDA `render` and `render_samples` were tested after priming a valid cache,
then enabling Absorption without Glass data. Both refuse the input, preserve the
enabled flag, and render again after an explicit restoration of valid settings.
Evidence: `gpu-strict-models.json`. The missing-data failure does not retire the
device or retry with ordinary physics.

The embedded Physical models editor now keeps wide pages inside tab scroll
areas, so Apply and Cancel remain visible. Its text states that Fast and Final
both require complete data. A Final failure hides the active image progress
strip and settles the activity display to Preview failed. Desktop checks at
1000x720 and 2560x1417 exercised both modes, retained-image feedback, save gating,
visible Apply and keyboard Undo recovery. Wide tab content remains scrollable.
State histories and exact relevant file identities are in `desktop-final-layout/`.
These are expert walkthrough observations with CPU transport/presentation, not
representative-user studies or packaged/GPU-presentation acceptance.

`studio/pushforward.py` implements an experimental mesh plus full-domain signed
correction. The surrogate matches constant triangle-mean power, affine mapping
and the native degenerate centroid rule. Strictly unknown vertices never enter
the surrogate. Hidden openings and hidden obstructions are corrected in
expectation; finite samples still have noise and float32 raster roundoff. Raw
residual accumulation is FP64 and is never clamped. Numerical completeness is
reported separately from accuracy qualification, which stays false.

`studio/bokeh_forward.py` implements finite luminous discs plus the native
background. It samples the full front aperture and includes projected-area and
inverse-square factors. Analytic view-factor and tilted-emitter tests check the
normalization; native CPU checks cover reciprocity for ordinary, coated and
unpolarized Jones transport. Overlapping discs and unvalidated polarized sources
are refused. Comparisons must use a Bokeh-lights scene and all 35 lights. The
background still uses pixel centres, an explicit unresolved filter difference.

The method references are PBRT's [light-transport equation](https://www.pbr-book.org/4ed/Light_Transport_I_Surface_Reflection/The_Light_Transport_Equation)
and [bidirectional transport](https://pbr-book.org/3ed-2018/Light_Transport_III_Bidirectional_Methods/Bidirectional_Path_Tracing),
which describe transport measures, geometric connection factors and sampling
weights. They inform the design; the local analytic and native checks establish
the implementation's actual evidence boundary.

## Initial CUDA prototype screen

`gpu-prototypes/summary.json` preserves candidate and reused reference identities
separately. The corrected point references have unchanged native transport,
incident domain, independent scrambles, input projects and image filter. Strict
and former lenient preparation produce identical projects for these valid inputs.
This reuse does not present the old source digest as current.

At 160 pixels, grid33 and four residual replicates, the initial serial-orchestrated
control variate gives:

| Case | Residual samples per replicate | RGB energy error | Median prepared frame |
| --- | ---: | ---: | ---: |
| Gauss | 512 | +0.15 to +0.28% | 1,369 ms |
| Gauss | 4,096 | +0.027 to +0.043% | 2,492 ms |
| Clipped Gauss | 512 | -0.91 to -1.11% | 1,205 ms |
| Clipped Gauss | 4,096 | -0.038 to +0.086% | 2,301 ms |

Energy improves substantially, but the clipped high-budget image differs from
the current refined mesh by 14.5% L1 and has signed residual noise. The refined
mesh is not ground truth; nevertheless the displayed grain rejects this
configuration for Fast. Three timing repeats on a shared host are a screen,
not a general speed or matched-quality claim. Same-sample actual CPU/CUDA
singlet images agree at existing frame tolerances, with maximum absolute
difference 1.56e-13.

Forward bokeh at grid17, 256 launch samples, four emitter samples and four
replicates has RGB energy differences within 0.042% of the dense reverse
comparison and costs 4.15 seconds. At 1,024 launch samples, eight emitter samples
and eight replicates, differences are within 0.073% and cost is 16.06 seconds.
The reverse comparison uses eight consecutive 1,536-sample R2 phases at 3x
spatial resolution, box-filtered to the 160-pixel image. Its split noise indicator
is 8.08%; deterministic phase spreads are heuristic. Raw forward/reverse L1
differences of 8.91% and 6.98% therefore cannot establish shape accuracy.

The common-exposure `gpu-prototypes/plots/prototype-comparison.png` was inspected.
Forward bokeh fills the blur discs seen in the reverse render, while current
Fast has sparse dots. The clipped flare correction has conspicuous signed
sampling grain. Display clipping and gamma are confined to the figure; stored
linear values retain negatives. Neither result is promoted by this screen.

Claude's CPU handoff passed 1,435 tests with 58 skipped under a forced CPU
configuration (`claude-cpu-suite.txt`). Subsequent independent repairs passed
149 focused checks with RuntimeWarnings as errors and 57 final UI/model/help
checks; the counts overlap and must not be added. Nine new defect cases were
observed red before their repairs. See `final-scope-tests.xml`,
`post-review-tests.xml` and `final-ui-tests.xml`.

The following phases implemented bounded transport batching, matching adaptive
surrogates, optional fused rasterization and sparse signed accumulation. No
production estimator/default, native binary or package has been replaced.

## Batching and matching surrogate

The prototypes now batch transport by spectral band and bounded groups of
paths/replicates or lights/emitters. A serial implementation remains available.
The refined surrogate uses production midpoint refinement, with a locator that
follows the same leaf partition used by the raster. Full-disk residual samples
retain support outside every visible mesh component. Optional fused rasterization
combines maps before float32 raster accumulation; sparse accumulation changes
only the order of the signed FP64 residual sums.

The first CUDA batching screen is retained under `gpu-batched/`. At 160 pixels
and identical uniform-surrogate sample budgets, serial / batched / fused medians
were 1,038 / 362 / 296 ms for Gauss flare, 1,230 / 357 / 260 ms for clipped Gauss,
and 4,296 / 2,435 / 1,771 ms for forward bokeh. Those are prototype-to-prototype
dataflow comparisons, not matched-error improvements over production Fast.

At 640 pixels, the refined 512-by-four flare cases still took 4,123 and 3,369 ms;
the lower-budget bokeh case took 24,530 ms in one timing repeat. Stage measurements
showed repeated dense host reductions and background geometry dominating the
frame, so a native transport rewrite was not justified by those measurements.

## Host reduction and final CUDA screen

`gpu-host-reduced/summary.json` records the final source/native/runtime identity,
RTX 3090 / driver 617.42, prepared input digests, stage timings, discrete outcomes,
memory counters, and three prepared-frame timing repeats per measured case.
Its digest is `a078a6c0578676a763de168f54f5f31c4ddd55e9a8336c0e008aefb6f3f462b5`.
The old integration reference and previous timing identities are recorded
separately. The screen retained about 45 MB, below its 64 MiB output bound.

Sparse reduction buffers signed pixel/value pairs and performs one FP64 image
reduction per replicate, flushing early when its point threshold is exceeded.
It retains every sample. The threshold permits one incoming contribution beyond
the limit before flushing; it is not an absolute allocation ceiling. Releasing
per-map mesh images after accumulation also removed an accidental long-lived
allocation. Claude measured the CPU Python-allocation peak falling from 1.36 GiB
to about 108 MiB at 640 pixels; that is not a CUDA memory measurement.

The bokeh background computes each pixel's cone geometry once and reuses it for
the original sample stream. `ConeDomain.sample` calls the extracted pure direction
map with the same expressions, density and solid angle. The coordinator found
and repaired an additional budget case: a whole pixel grid could exceed the ray
budget. Background transport now tiles pixels as well as samples. Real CUDA
checks at 32-, 160- and 4,096-ray limits traced all 6,912 expected rays and matched
the serial background bit for bit. Forward mesh chunks still have a minimum of
one complete map; `max_ray_bytes` is a chunking target for that route, not a total
process-memory ceiling.

All flare timings below cover all 66 order-2 paths, grid33 and four replicates.
The refined surrogate uses two refinement levels. Bokeh uses all 35 finite discs,
grid17, 256 launch samples, four emitter samples, four replicates and 16 background
samples. Fused raster and sparse accumulation are enabled.

| Case | Long edge | Residual samples | Median prepared frame |
| --- | ---: | ---: | ---: |
| Gauss flare, uniform | 160 | 512 | 211 ms |
| Gauss flare, refined | 160 | 512 | 730 ms |
| Gauss flare, uniform | 160 | 4,096 | 607 ms |
| Gauss flare, refined | 160 | 4,096 | 1,315 ms |
| Clipped Gauss flare, uniform | 160 | 512 | 155 ms |
| Clipped Gauss flare, refined | 160 | 512 | 526 ms |
| Clipped Gauss flare, uniform | 160 | 4,096 | 399 ms |
| Clipped Gauss flare, refined | 160 | 4,096 | 935 ms |
| Gauss flare, uniform | 640 | 512 | 233 ms |
| Gauss flare, refined | 640 | 512 | 773 ms |
| Clipped Gauss flare, uniform | 640 | 512 | 193 ms |
| Clipped Gauss flare, refined | 640 | 512 | 529 ms |
| Forward bokeh | 160 | 256 launch samples | 1,138 ms |
| Forward bokeh | 640 | 256 launch samples | 11,176 ms |

Against the prior batched implementation at the same configuration, 640-pixel
refined flare improves by about 5.3x and 6.4x. Bokeh improves by about 2.2x, with
only one prior 640-pixel timing repeat. These are shared-host engineering screens,
not portable performance guarantees. The bokeh background still costs about
10.4 seconds, including about 2.3 seconds of nested transport in the retained
instrumented frame; it remains the dominant cost.

The first independent CUDA comparison passed the established frame tolerance
(`rtol=3e-6`, `atol=1e-9`) but failed the tighter FP64-only expectation. An isolated
component probe found the difference in the mesh: an identical dense render also
varied by 3.20e-10, while dense/sparse signed residuals differed by 5.20e-19.
The native raster uses float32 atomic additions. The final screen therefore
separately tested whole frames at the established tolerance and replayed identical
raster results while rerunning CUDA transport and verifying identical raster
inputs. With raster variability isolated, maximum dense/sparse image differences
were 2.17e-19 for Gauss, 3.39e-21 for clipped Gauss and 8.67e-19 for bokeh. All
discrete statuses, unresolved fractions and surrogate counts matched. This is
arithmetic/dataflow evidence, not a physical accuracy bound.

The common-exposure `gpu-host-reduced/plots/refined-comparison.png` was inspected.
Refinement reduces mesh steps, but signed sampling speckle is still visible,
especially in the clipped case at both residual budgets. At 160 pixels, refined
512-by-four RGB energy errors are +0.113 to +0.172% for Gauss and -0.508 to -0.784%
for clipped Gauss. At 4,096-by-four they are +0.018 to +0.041% and -0.034 to +0.154%.
The clipped images differ from production refined Fast by 7.39% and 7.94% L1;
that comparison is not ground truth. Neither energy agreement nor a smooth
surrogate establishes the requested spatial fidelity.

Final affected verification includes Claude's 153 host/prototype checks with
RuntimeWarnings as errors and 198 dependent sampler checks with 27 GPU skips.
The coordinator then ran those 27 actual GPU checks successfully
(`cone-gpu-tests.xml`). The background-budget repair passes 27 focused checks
(`host-bound-tests.xml`), and the regenerated message catalog passes 24 final
help checks (`final-help-tests.xml`). These scopes overlap earlier suites and
must not be summed. Scoped Ruff and whitespace checks pass. No packaged or
clean-machine checks were performed; the desktop evidence described above uses
CPU transport and presentation.

## Qualification decision

The redesign is worth pursuing: bounded shared transport and host data reuse
produce substantial measured savings while preserving the tested arithmetic.
This implementation is an experimental foundation, not an accepted replacement
for regular or Fast rendering. All prototype reports retain `qualified=false`.

Open gates are explicit: the regular reconstruction has demonstrated boundary
bias; the corrected flare still needs lower residual variance and resolved
spatial references; forward bokeh needs a common background/light pixel filter,
broader enabled-model reciprocity checks and lower latency. General chart-scene
quadrature is unchanged. No tolerance was selected merely to make a candidate
pass, and no near-one-to-one or 100% physical-accuracy claim is made.

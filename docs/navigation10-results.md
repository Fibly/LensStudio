# 0.10.0 navigation, rendering and learning results

This candidate uses schema 4, Qt 6.11.2 and native ABI 10. The original 0.9.0
tester archive and earlier evidence are preserved. Implementation and measured
target admission are separate; this build remains a tester candidate.

## Navigation

The lens and focal-surface views share an orthographic camera in logical Qt
pixels. Upright turntable orbit uses screen axes, clamps manual pole crossing,
and preserves the selection pivot. Middle mouse orbits, Shift+middle mouse pans,
wheel zoom anchors under the pointer, and Escape restores the gesture. Losing
focus or switching documents terminates the gesture. Standard views are distinct
and saved 3D cameras survive 2D/document switches.

GPU navigation uploads a cached world mesh and camera uniforms. Surface picking
uses cached triangle bounds and selects the nearest intersected surface. Sag,
surface transforms, Solid/Fake Glass/Wire and the flat sensor remain shared with
CPU presentation. Optical state and Undo history do not change during navigation.

Complex-prescription desktop profiling also found a synchronous scientific focus
solve in viewport loading. The illustrative waist overlay now uses direct
sampled transport; the strict engineering diagnostic is retained separately.
Its focus estimate uses the full sampled bundle, while at most 13 display rays
are drawn. Camera axes are cached through unchanged orientations, and a repaint
during document camera reset initializes a valid scale. These changes keep
viewport work bounded while preserving the scientific calculations.

Actual source-window probes at 1440×980, viewport 462×569 logical pixels and DPR 1
passed on Vulkan, D3D11 and CPU. GPU navigation p95 was below 16.7 ms in all
measured modes and warm empty-space hover below 4 ms. These are submitted-window
measurements on this RTX 3090, not guarantees at every viewport size or driver.
Final packaged reports and screenshots are supplied under `verification/`.

The frozen executable passed all CPU/Vulkan/D3D11 functional navigation checks.
Its maximum Vulkan navigation p95 was 13.204 ms and warm hover p95 1.023 ms.
D3D11 warm hover stayed below 0.948 ms, but Double Gauss Wire navigation reached
18.130 ms and missed 16.7 ms; its Solid/Glass and the other measured modes passed.
CPU checks establish functional presentation, not GPU frame-time qualification.

## Flare accumulation and presentation

The tile raster bins large pupil footprints into 8×8 pixel tiles and accumulates
each pixel in double precision. Interior tiles avoid polygon clipping; boundary
tiles retain exact triangle/pixel areas. Degenerate/tiny footprints conserve
energy. Capacity overflow executes each complete original footprint once, and
allocation failure falls back before partial accumulation. Optical refraction,
reflection paths, dispersion and physical weights remain intact.

The alternating scatter/tile benchmark includes ordinary Zoom/Double Gauss,
polarization-weighted Double Gauss, clipped weighted pupils and anamorphic lenses.
Initial median solver gains were 1.09–1.46×. The three refined dense comparisons
had maximum channel energy error 1.232% and normalized image L1 below 2.803%.
They passed the 2%/5% thresholds. These refined comparisons do not qualify every
interaction grid, caustic or reflection order.

The final alternating solver rerun measured 1.07–1.51× median gains with unchanged
dense accuracy. Absolute desktop timings are reported with their host conditions;
GPU contention was observed during one complex-preset run and that report is
retained separately rather than treated as an uncontended frame-time result.

The flare inspector and main image now share an immutable linear frame and one
tone-mapped image when their cleanup settings match. Exposure, comparison and
desqueeze controls stay independent. Optional cleanup remains off and raw linear
exports retain bright features. The final whole-desktop report counts solver,
CPU presentation and submitted GPU presentation. The 33 ms 1280×720 target and
2× new complex-flare gain remain unmet; see the supplied timing rows.

Final frozen Vulkan-window measurements, 1280×720, complete order-2 paths,
30 warm submitted frames per case:

| Lens | Paths | CUDA warm p95 | OptiX warm p95 | Viewport document setup |
| --- | ---: | ---: | ---: | ---: |
| Zoom study | 6 | 68.0 ms | 61.0 ms | 7.7–9.2 ms |
| Double Gauss study | 66 | 125.5 ms | 98.5 ms | 7.9–15.2 ms |
| Samsung 18–200 | 465 | 231.1 ms | 271.1 ms | 13.2–29.0 ms |
| Sigma 70–210 | 465 | 296.3 ms | 323.3 ms | 15.0–32.4 ms |
| Superwide anamorphic | 253 | 166.5 ms | 170.5 ms | 19.1–33.6 ms |
| Sigma 24 mm Macro | 210 | 255.5 ms | 171.0 ms | 15.4–34.7 ms |

These whole-desktop timings are substantially above the 33 ms target. Source
solver and packaged presentation timings have different scopes; neither replaces
the other. GPU/driver snapshot and stage/presentation rows are included. Repeating
on a fully controlled desktop is an additional performance gate. A source
profile exposed synchronous focus and excessive display-ray work; the final
build removes those costs, yet transfer/presentation and complex transport still
need optimization. Original-simulator matched baselines remain unperformed.

Some installed complex presets also retain numerical-transport warnings at the
interactive grid. The app labels their images incomplete; finite/nonblank output
and complete path enumeration alone do not establish scientific qualification.

Reference transport retains the earlier resident weighted sampling work. The
0.9.0 noise/throughput measurements are historical evidence, not a new 0.10.0
matched-time noise qualification. This raster change does not establish a new
50% stochastic-noise reduction or remove genuine caustics.

## Complex installed Lens Sim presets

The installed 5.2 Lens Sim library was inventoried read-only. Four prescriptions
were benchmarked without changing or distributing their source files. The source
CUDA measurements below include cold preparation, complete order-2 flare paths
and a Quick Jitter run. Rendering was not competing with another owned GPU task.

| Installed preset | Surfaces | Sensor bokeh before | Sensor bokeh now | Fast lights, warm | Reference lights, 6 samples | Flare, cold 1280×720 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Samsung 18–200 f/3.5 ED OIS | 32 | >40 s, timeout | 54.7 ms | 18.0 ms | 378.5 ms | 99.3 ms |
| Sigma 70–210 f/2.8 APO Zoom | 32 | >40 s, timeout | 44.8 ms | 21.0 ms | 140.4 ms | 113.6 ms |
| 24 mm f/2.8 1.332× superwide anamorphic | 24 | >40 s, timeout | 39.7 ms | 22.4 ms | 150.0 ms | 69.2 ms |
| Sigma 24 mm f/1.8 EX DG Aspherical Macro | 22 | >40 s, timeout | 55.6 ms | 15.9 ms | 267.8 ms | 90.0 ms |

Fast cold calibration still costs 90–288 ms at 640×400. Reference lights were
640×400 with six samples per pixel; their timings do not imply converged noise.
Cold flare timings are solver measurements, separate from whole-desktop warm p95.
The baseline used a 40-second timeout, so the prior bokeh time is a lower bound.

Sensor bokeh now uses direct front-surface sampling, actual sag/transforms and
refraction/clipping, with incident area/solid-angle and Fresnel/physical weights.
It retains relative irradiance, physical millimetre scale and sampling status.
This is a sampled geometric preview: small/disconnected pupils may need more
samples and no convergence is implied. Scientific point bundles and focal/wave
calculations keep stop-aimed sampling. Shared CUDA reachability maps and parallel
aiming seeds also accelerate applicable strict solves; CPU parity is covered by
independent regressions.

Selected-point bokeh exit bundles are immutable and cached with a 32 MiB limit.
The current sensor and best-focus images share one trace. Reprojecting the same
49-grid exit bundles at a shifted plane took 24–28 ms on these presets, including
cache validation and image reconstruction with no additional optical tracing.
Revisiting a field or
changing only the observation plane reprojects those rays; changes to resolved
surfaces, aperture, field, distance, wavelengths, sampling or physical models
invalidate reuse. Dependencies are evaluated before deciding that an optical
change is equivalent. Main Fast image calibration already shares its backward
rays across light-grid motion. Reconstructing a sharper point-source bokeh from
those backward image samples needs a separate reciprocal-sampling qualification.

On the feasible Sigma zoom, Quick Jitter fell from 13.26 s/45 evaluations to
5.35 s/62 evaluations including CPU validation, a 2.48× elapsed-time improvement
while completing more work. A profiler identified repeated whole-prescription
copying and acquisition decoding. Candidate reuse and deferred materialization
remove that overhead without replacing measured merit. The other three presets
finish constraint rejection in 0.70–1.11 s: their slopes, edge clearance or asphere
departure violate the selected default search limits. These are explicit
infeasible results, not successful lens optimizations.

Evidence: `verification/lenssim/baseline-before-aiming.json`,
`verification/lenssim-final/performance.json` and the final packaged desktop
stress report. Source timings were collected under cProfile on both runs; they
are reproducible comparisons of those requests, not universal hardware claims.

## Jitter and model qualification

The 100,000-record curriculum and trained model are complete. 37,244 records
passed paired objective convergence; the other records retain feasibility or
failure evidence. Splits contain complete independent families and exclude all
bundled acceptance studies. The corpus audit found zero exact cross-split
descriptor duplicates and reproduced 64 independent family labels; 98.4375%
remained converged at a denser pupil grid. Expert review and broader optical
equivalence remain additional work. See [model provenance](jitter-model-provenance.md).

Trees won over the neural ensemble on calibration-family prediction error.
Signed physical-unit uncertainty, familiarity checks, supported-head checks and
per-family admission are explicit. Pretrained and local residual models rank the
same proposal pool. At least 20% conventional exploration remains. Every accepted
candidate uses measured optical results and independent CPU pupil refinement.

Jitter reports sampled Search merit separately from CPU verified progress,
proposal overhead and abstention reasons. Dense progress timing is normalized by
its actual pupil density when reserving final work. Compatible local measurements
are bounded to 192 records and isolated by the starting optics and request;
checkpoints freeze that learning snapshot. Storage failures do not abort search.
Geometry constraints are checked in every requested configuration/control pose.

Held-out conventional/local/pretrained/hybrid comparisons include all acquisition
and CPU verification time within identical Quick budgets. Unreached verified
targets count as failure. No family is admitted by default. All six bundled
studies currently abstain on familiarity checks. Broader pretrained wave, image,
flare and circle-focus heads are deferred; their physical optimization goals
continue using conventional/local measured search.

The final comparison includes 108 runs: nine complete held-out families, three
seeds and four search methods. Hybrid versus conventional median results were:

| Family | Time to verified baseline merit | Verified merit improvement | Feasible trials, both methods | Admission |
| --- | ---: | ---: | ---: | --- |
| Ordinary | 0×; target unreached in the median | −1.60% | 9/9 | Experimental |
| Aspheric | 1.14× | 30.78% | 9/9 | Experimental; below 2× speed target |
| Anamorphic | 0.33× | 2.72% | 9/9 | Experimental |

The aspheric result meets the quality target in this small generated-family
comparison but misses the speed gate. It does not qualify the installed complex
prescriptions, all of which currently abstain as unfamiliar designs. These
results support continued experimental evaluation, not default ML promotion.

## Delivery limits

The final package includes actual CPU/Vulkan/D3D11 desktop and navigation probes,
normal startup and recovery evidence, full source regression results, CPU/GPU
interchange self-tests, frozen-source/native/asset checks, model/corpus provenance,
and complete ZIP member readback. Its release ledger leaves failed and unperformed
gates visible. The affected tester PC, clean-machine installation, other GPUs and
drivers, human input acceptance and production Blender scenes remain external.
Use [the concise checklist](TESTER-QUICKSTART.md) when reporting tester results.

The final source regression suite passed 483 tests against the rebuilt ABI 10
release backends. One existing Euler-angle gimbal-lock warning was retained; no
test failed. The archive records the exact executable, model/native/shader hashes
and complete member readback, rather than treating source tests alone as package
acceptance.

Both final CPU/GPU interchange self-tests passed. Two normal frozen launches
reached a stable Vulkan/CUDA desktop and closed normally. Source-owned helper
fault injection verified one CPU recovery, remembered fallback, corrupt-setting
recovery and rapid relaunch. This evidence still does not reproduce the affected
tester's original fatal startup event.

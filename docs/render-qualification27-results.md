# Renderer qualification and tester release work, October 27

Qualification remains in progress. The measurements below cover specific
renderer versions, examples and hardware. See the [earlier renderer
study](render-redesign26-results.md) for the original comparisons.

## December 11 live flare motion on long lenses

For lenses with at least 21 surfaces, dragging the flare light now uses
a transient CUDA preview. It traces every requested reflection path at
every wavelength. It estimates each ghost's energy, center and shape from
32 double-precision pupil rays per band and draws a filtered ellipse.
The common two-reflection case shares the return path up to the second
reflection when the physical model allows it. For polarization or coatings
with at least 500 paths the preview uses eight samples per path and band.
The sample layout stays fixed during motion.

This preview can soften caustics, miss narrowly clipped ghosts and shift
brightness. It bypasses the frame cache. On release the selected Fast or
Final mode computes its own image. Final still uses the full 96-ring
area integration, adaptive boundary treatment and the configured spectrum.
The optical calculations run on CUDA. OptiX handles visibility for scenes
with geometry. The CPU submits work and handles the UI and diagnostics.

### Editor benchmark

Run `python -m scripts.benchmark_flare_drag results.json` on each build.
The test drives the Qt light control offscreen for four seconds after the
first draft. It counts new drafts received by the editor, excluding display
scanout. The editor limits requests to 45 Hz. The test uses the Double Gauss
study with added weak menisci, three wavelengths, all two-reflection paths,
320-pixel output and 50% preview. Window sizes are 1120 × 720 for 20 elements
and 1500 × 950 for 24 and 32. The old preview could reduce its resolution
during the gesture. The new one holds its requested resolution throughout.

[Timing chart](images/flare-drag-rtx3090.png) · [Measurements and frame timestamps](flare-drag-rtx3090.csv)

The before run used the previous GPU library and Python frame dispatcher
with the prior adaptive, cached draft route restored in the benchmark.
The new local SM 86 GPU library has SHA-256
`3fa87c3324b22daae4a48b815693c97ca73008264bc9f11879d2f74f773e542a`.
These results apply to this source checkout on an RTX 3090.
The earlier 40-case chart below measures a different stage of the work.
Its three-second editor test also used a different gesture.

| Lens | Paths | Before (Hz) | After (Hz) | Speedup | 95th percentile interval after | Other run (Hz) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 20 elements | 780 | 19.25 | 41.50 | 2.16× | 31.2 ms | 42.00 |
| 24 elements | 1,128 | 12.00 | 33.25 | 2.77× | 41.7 ms | 41.00 |
| 32 elements | 2,016 | 5.50 | 33.25 | 6.05× | 47.0 ms | 22.25 |
| 20 with two tilted aspheres | 780 | 14.00 | 42.00 | 3.00× | 29.3 ms | 36.75 |
| 24 with polarization | 1,128 | 3.50 | 35.00 | 10.00× | 37.2 ms | 17.50 |
| 32 with polarization | 2,016 | 1.75 | 17.50 | 10.00× | 94.3 ms | 9.75 |

Both runs used the same installed code. GPU utilization was still at 99%
after the first run (last column). The chart uses the entire repeat run,
which began after three low-utilization readings. Load rose again by the
end. These are desktop measurements with variable contention. The regular
32-element case averaged over 30 updates/s on the repeat, but gaps still
exceeded 33 ms. The polarized 32-element case fell short in both runs.

### Final checks

The automatic release check moved the light, released it in Final and
waited for the new 160 × 107 image. The completed report used 96 rings.
Escape restored the original light on the large and constrained layouts.
The three full renders below used the same light and lens parameters as
the saved images. The error is the sum of absolute linear RGB differences
divided by the original image sum. It is consistent with floating-point
accumulation order. These checks establish agreement with the previous
build. No laboratory reference is available for the synthetic lenses.

| Elements | Final rays | Final time | Relative RGB error | Motion vs Final |
| ---: | ---: | ---: | ---: | ---: |
| 20 | 161,820,144 | 14.61 s | 4.32 × 10⁻¹⁶ | 9.57% |
| 24 | 234,070,348 | 23.70 s | 4.70 × 10⁻¹⁶ | 9.70% |
| 32 | 412,920,508 | 59.36 s | 4.79 × 10⁻¹⁶ | 9.45% |

The accelerated motion estimator is unsuitable for export or quantitative
analysis. A common eight-sample pattern shifted polarized draft power by up
to 17.4% versus the 32-sample preview. Two concentric squares made the
pixel error worse. Rotating a fixed spiral by reflection pair reduced the
maximum total power difference to 3.8% on those three cases. Individual
pixels can still differ substantially. Neither trial changed Final.

The 206 renderer checks and the Qt overlay test passed. The independent
centered, decentered and clipped Double Gauss checks at 640 and 1280 pixels
passed the energy and centroid budgets in both Fast and Final.

## December 11 follow-up for complex lenses

[Full timing chart](images/device-frame-rtx3090.png) · [Measurements and individual runs](device-frame-rtx3090.csv)

The second pass compares the GPU build ending in `f840b3` with
`18a5383a87c4c81e4ae7ce986a5b60d899eb7a0f5fdebf841e72091b2177037a`
on the same RTX 3090. Both are local SM 86 builds. The chart separates the
five available original renderer timings from this comparison. All timings
include GPU execution, readback and frame diagnostics. They exclude project
preparation, the editor cache, first-use compilation and presentation.
Run `python -m scripts.benchmark_device_frames <folder>` from the project
root, then use a separate folder and `--reference <folder>` for a comparison.
Each run saves a raw RGB array and JSON timings per case.

The six-element case uses the Double Gauss study. Two synthetic prescriptions
add weak menisci to both ends. The 12-element case includes two tilted
polynomial aspheres. The 20-element case has 40 refracting surfaces and a
central stop. All three trace every two-reflection path and all three bands.
The 40 cases use the median of 21 warm drafts or three warm completed frames,
except for the six long-lens Final cases, which each use one timed frame
after a draft warm-up. The benchmark now gives the stop a stable ID across
processes. The original before runs used generated IDs, so their raw comparisons
use the same template parameters, mode and dimensions. The generated ID
does not participate in the optical equations.

The biggest improvements on the stress lenses were the 160 × 107 Fast
flares. The 12-element lens went from 4.481 s to 0.448 s. The 20-element
lens went from 8.042 s to 1.158 s. Its Final flare took 15.14 s, down from
39.67 s. The first sweep recorded slower times for the six-element 640-pixel
Fast chart and the 20-element chart draft. Repeating those tests with the
two builds alternating gave 2.602 s to 2.440 s and 34.6 ms to 32.7 ms.
The 20-element Fast chart recheck gave 2.235 s to 1.698 s. Both sweeps are
shown. Timing varied under desktop load, so small speed differences should
be treated cautiously.

Across the 40 images, the largest raw RGB change was 0.282% or less in
Fast and below 0.001% for every Final image. These values compare builds.
For the 12- and 20-element lenses we also checked the reduced Fast grid
against 48 rings at 160 and 640 pixels. Among ghosts contributing at least
0.01% of total power, the largest channel change was below 0.088% and the
largest centroid shift was 0.036 pixel. These are convergence checks.
The synthetic lenses have no independent laboratory measurements.

The running Qt editor was timed offscreen over three seconds per edit.
The tests moved the light for flares and changed sensor distance for focus
and bokeh. Rates count delivered drafts, excluding monitor scanout. The
20-element flare rose from 4.3 to 13.1 updates/s, including the initial
frames before the resolution adjusts. Releasing the light restored the
320 × 213 Fast result. Six-element bokeh ran slower on the first editor
pass (39.0 to 32.4 updates/s). Two additional runs per build in the same
editor averaged 35.6 and 35.2 updates/s, respectively. There is no clear
live bokeh improvement for that lens.

All 200 targeted tests and the CUDA / OptiX startup probe passed. We
rechecked the independent chart, depth, focused-light, grid and 66-path
flare references described below. All significant flare paths remained
within their existing limits, with worst Final power and centroid errors
of 0.0505% and 0.0371 pixel. The focused-light Final difference was 0.106%.

### What changed

* Adjacent pupil triangles reuse the same bisected aperture crossing. Ghosts
  share the incident optical state up to a checkpoint preceding the first
  reflection. This optimization is limited to unweighted paths, with at most
  48 MiB of temporary checkpoint storage. Polarized and coated paths still
  evaluate their complete physical state. Ray transport retains double precision.
* Aligned spherical systems without barrel or physical weighting use a
  specialized intersection kernel. The general solver still handles tilted
  surfaces and polynomial aspheres. When a Newton update rounds back to the
  same value, it attempts the existing interval certificate immediately.
  A failed certificate still goes through root isolation.
* Reducing every background pixel to 32 samples introduced about 0.94%
  raw change in the 160-pixel bokeh test. The retained Fast pass integrates
  the dim surround on a coarser grid only if the GPU pilot assigns every
  disc to forward integration. Light footprints stay at full output size.
  Focused or overlapping lights keep full camera resolution.
* For prescriptions with at least 21 surfaces, Fast uses 24 pupil rings
  through 320 pixels, 32 through 640 and 48 above that. The 16-ring trial
  had larger energy and centroid deviations on both long lenses. The
  resolution thresholds apply identically to individual ghosts and the
  complete frame. Final keeps 96 rings. At the two smallest motion tiers
  long lenses also reduce draft rings. Release always restores the selected
  completed-frame settings.

## December 11 first GPU frame renderer

The editor now uses CUDA for optical transport, aperture clipping, spectral
integration and flare rasterization. OptiX traces visibility for the chart,
depth cards, light grid and imported meshes, including mesh shadow rays.
Sequential refraction and internal reflections use double-precision CUDA math.
No triangle approximation replaces a lens surface. CPU work still includes
prescription validation, packing, command submission, diagnostics, display
and file I/O. Independent analysis and audit functions remain separate.
Preview and queue failures no longer trigger a CPU render.

Motion has a separate cache key. Dragging uses a smaller sensor grid and
fewer rays. A sustained missed frame budget reduces only the live flare
resolution. Releasing the control recomputes Fast or Final at the selected
preview size. Final uses the linear power integral over pixel footprints,
including a launch-space clipper for nearly singular projections. The motion
approximation never enters a Final export.

Local measurements use a GeForce RTX 3090, driver 610.88 and the SM 86
development build. The evidence directory is
`validation/render-perf-profile-20261103/continuation/`. The comparison uses
the prior workspace renderer and identical Double Gauss inputs. Each timing
is a median of three uncached calls after preparation. Image error is the
sum of absolute differences divided by the prior raw RGB sum. Independent
accuracy checks follow the comparison.

| Subject | Size | Quality | Prior | GPU frame | Raw difference |
| --- | --- | --- | ---: | ---: | ---: |
| 66 flare paths | 640 × 427 | Fast | 9.989 s | 0.486 s | 0.0683% |
| 66 flare paths | 160 × 107 | Fast | 2.301 s | 0.307 s | 0.0352% |
| 66 flare paths | 160 × 107 | Final | 6.654 s | 1.349 s | 0.0117% |
| Lights, +2 mm defocus | 160 × 107 | Fast | 4.927 s | 0.494 s | 0.1570% |
| Lights, +2 mm defocus | 160 × 107 | Final | 48.253 s | 3.883 s | 0.0374% |

The first Fast bokeh call in a fresh process took 11.59 s including OptiX
initialization. Both subsequent calls took 0.49 s. Full-resolution Final
images are offline work. On the normal lens, 1280 × 853 Final flare took
2.05 s. Camera Final uses 16,384 samples per band per pixel for chart and
depth, so large camera renders take substantially longer.

The running Qt editor used offscreen presentation. Over three seconds of
continuous edits, the 320-pixel focus chart averaged 42.3 updates/s. The
192-pixel flare draft averaged 36.7 updates/s with all 66 paths. A separate
mouse drag on the light compass averaged 37 updates/s. Escape restored the
prior project and release produced the configured 320 × 213 Final frame.
These timings cover editor delivery and exclude physical display scanout.
Render settings were checked at 580 × 780 and 360 × 430, including keyboard
focus, invalid output size, correction and cancellation.

The separate independent check uses the saved `power-reference` path
measurements linked by `native-path-preserve-bracket-current`. All 66 paths
were enabled in normal, decentered and clipped cases at 640 × 427 and
1280 × 853. Among the significant paths, the largest channel power error
was 0.0505% in Final and 0.2273% in Fast. The largest centroid shift was
0.0371 pixel in Final and 0.2157 pixel in Fast. These are nominal comparisons
against the recorded means. Sampling uncertainty and independent physical
qualification remain separate from the sampled transport status.

The initial camera-only approach missed small defocused lights. Forward
integration solved that case but sampled a focused singlet disc too sparsely.
The focused fixture had 42.4% normalized image error despite a total energy
error under 0.03%. Increasing the source grid from 4 to 24 rings still left
3.75% error. The GPU now compares pupil spread with motion across each source
at each wavelength to assign focused discs to camera integration. The
estimators own disjoint contributions. Overlapping discs retain the camera
visibility rule. In the resulting build the focused singlet excess above
the surround differed from its independent reference by 0.106% in Final
and 0.224% in Fast. On the 16 × 12 light grid, Final error was 0.0803%.
The largest Final error among the 16 × 12 chart and depth fixtures was
0.407% on the checkerboard. These small fixtures do not establish accuracy
at every resolution.

The performance measurements above used lens_gpu.dll SHA-256
`27b14a38c76294115a0e4a35fe7093856d25e7bb415c4fb5f0e7f79af8d79e9c`.

The earlier adaptive engine remains available for offline comparisons.
Tighter root tolerances and finer grids alone left clipped corners unresolved.
When both normal probes transmit, the audit now checks out to the parent
edge distance and retains a verified midpoint if it brackets the crossing.
Default audits that still hit the depth or bracket limit retry once at half
the starting mesh spacing. The report includes the first pass and counts
the extra rays and time. Explicit settings bypass the retry.

After this audit repair the local lens_gpu.dll SHA-256 is
`fe8eceb61e9eee8ff316f534f5a2c9231b79d39a1aedb0d7a25a25db41f840b3`.
The CUDA and OptiX startup probe passed. All 130 targeted renderer, failure,
cancellation, model validation, cache, editor and export checks passed, as
did 28 flare checks, including all five difficult ghosts in both engines.
The 192-pixel bokeh draft delivered 42.6 updates/s during a three-second
focus edit and 39.6 updates/s in a second run at +7 EV. Release restored
the 320 × 213 Fast image. The full portable tester matrix and physical
qualification remain open.

## Earlier development checkpoint

Preserving an already-tested valid boundary bracket repaired the real640-pixel
Gauss curvature failure. Raising the curvature limit from8 to12 had not helped.
The repaired CUDA regression passes without unresolved limits, and the affected
native safety/camera/fold/line/linear-power/ownership suite passes49 tests.

The full independent66-path campaign now completes all normal, decentered and
clipped inputs at640/1280 in both modes. All66 normal paths pass at both sizes
and modes. Across all792 path/mode/size evaluations,780 have no unresolved
limits;12 decentered/clipped evaluations still fail boundary-bracket or mesh
refinement criteria. These remain release blockers even where power and centroid
are close to the independent reference. The campaign records each failure and
confirms its source identity stayed unchanged.

The complete chart/depth routes, whole-scene bokeh proof, matched-quality speed
comparison and final portable tester remain open. The masked35-disc camera
prototype failed and is excluded from the production design. Its refinement
counts must not be presented as progress toward release. Evidence for the
specific flare repair is `gauss-preserve-bracket-first.txt`,
`preserve-bracket-native-first.txt` and `native-path-preserve-bracket-current/`
under the validation directory. Five representative remaining failures are
retained as real-case regressions with `remaining-gauss-limits-red.txt`; no
budget or unresolved flag was loosened.

The earlier17:58 development checkpoint passed the focused checks below. Those
results apply to their recorded source and binary identities; subsequent native
changes require affected checks again. No new portable tester has been sealed.

The focused flux investigation separated transport quadrature from accumulation:
the single-band native FP64 integral differs from the independent4D reference by0.0306%,
while repeated FP32 frame additions lost up to0.50%. Production now accumulates
in FP64 and converts once at final readback. The CPU footprint raster also sums
in FP64. An analytic linear-brightness triangle separately exposed a64% pixel
error from uniform per-triangle power. Each pixel now integrates the linear
transport field over its launch preimage, including line and point caustics.
The sensor summary uses the same power field and its exact first moments.

Strict role selection and target pruning inspect every wavelength and keep
unknown outcomes distinct from blocked rays. Fast's pupil target quadrature now
starts with16 rings. The complete bokeh unit suite passes12 tests, including
the focused finite-emitter reference and the aperture/object crossover. The
separate native safety/power/line/fold/frame-ownership suite passes42 tests in
14.92 seconds. CPU analytic/control-variate checks pass42 tests, with3 GPU tests
deselected. These suites overlap and their counts must not be added.

Evidence: `linear-power-native-first.txt`, `linear-power-cpu-checks.txt`,
`bokeh-after-linear-precision.txt`, and `native-focus-precision27/`, under the
validation directory. The build logs and exact native hashes are retained in the
private coordinator record. The former uniform/centroid control-variate residual
was updated to match the new raster; affine linear-power cancellation is tested
sample by sample. No fidelity gate was loosened.

Claude is implementing the next agreed phase: measured profiling, native
integral-only camera evaluation, chart/depth pixel-area placement and the
nonnegative object/surround split. The final binary, all66 paths at640/1280,
Fast/regular convergence, whole-scene matched-quality speed, default UI routes,
packaged UI and exported-pixel checks remain open.

## Earlier native development checkpoints

The original resident flare screen's207/736 ms Fast/regular result was not
accepted: it lacked boundary, witness and terminal-refinement safeguards.
The guarded version takes1.945/5.29 seconds at160 pixels. Performance remains
open and must be measured again on the final implementation.

The independent three-circle aperture exposed a corner pixel error of77.7%
of peak in Fast and39.0% in regular. After midpoint retention, conforming shared
edges, full-disk witnesses and curved-boundary recovery, the corresponding
errors are0.0929% and0.0287%; Fast, regular and half-tolerance checks pass without
unresolved counts. Finite boundary-root placement uncertainty is reported
separately and does not certify unseen topology.

A real spherical-reflection caustic then failed by3.29%/1.28% raw image L1.
The repaired integrator retains four tested subtriangles, corrects their power
to the six-point quadratic rule and refines mapped-area variation. Against the
independent exact radial pixel-box integral, Fast/regular/tighter L1 is
0.06908%/0.00579%/0.00404%. Fast/regular L1 is0.06835%, every local pixel passes,
and regular changes by0.00549% at half tolerance. All three have zero unresolved
counts. The five fold regressions include GPU-context reuse; bounded scratch
cleanup fixes the otherwise unnecessary allocation failure after changing quality.

The point-source native bokeh checkpoint takes10.4/76.7 seconds at160 pixels,
versus28/248 seconds for the earlier host integrator. This is not a matched-quality
win against the pinned old renderer: its4.05-second result fails the spatial gate,
and an extrapolated time to converge is not accepted. The independent focused
finite-emitter case then failed by6.27%/3.75% L1. Another near-focus regression
failed against finer emitter quadrature by1.80% L1 and1.62% power. These earlier
results motivated the object-area integration and subsequent precision repairs.

Evidence is under `validation/render-qualification27/`:
`native-boundary-v2-fifth/`, `native-fold-root-fix4/`,
`native-bokeh-screen-turn10/`, and `focused-bokeh-after-turn10/`.
That historical combined native regression run had22 passes and one near-focus
bokeh failure. It was not accepted as a passing full suite.

Independent random, black and minified-checker chart references and an opaque
Depth-card overlap reference are complete. They integrate the pixel box and
aperture directly, with empirical scramble SEM below0.083% of peak. They are
reference evidence; the new chart and Depth routes still need acceptance.

No tester package has been created or accepted for the new renderer yet. The
remaining gates include independent640/1280 path moments, complete bokeh and
chart/depth accuracy and speed, final native builds, and packaged UI/export checks.

## Earlier host integration checkpoint

The independent post-repair screens pass the seven analytic flare cases, the
closed-quarter completion case, finite-emitter radial bokeh, bounded-point
accounting, conservative rear-domain coverage, exact quadratic field integration
and both explicit source contracts. The radial reference gives Fast and regular
0.07878% raw image L1, all local pixels passing, and a half-intensity radius error
of0.000753 pixel. CPU and CUDA match the frozen independent Jones/coherency
fixture within9e-15 relative power across six source states, three wavelengths
and plain/coated/absorbing cases, including warm contract alternation. These
are scoped integration/model-contract checks, not universal optical validation.

The real CUDA flare screen at160 pixels includes all66 Gauss order-2 paths.
Fast/regular raw L1 is0.0677%, with all local pixels passing; regular/tighter L1
is0.0528%. Unknown and unresolved counts are zero. Its initial Fast/regular
latencies are9.76/19.88 seconds. The first acceleration changes these to8.10/18.16
seconds with unchanged images. These are engineering stage profiles, not final
fair timing repeats.

**Performance has not passed.** The immutable old Fast flare at grid65 with two
refinement levels passes the aggregate image gate against the tighter candidate
in about0.28 second at160 pixels. Grid129 takes about1.1 seconds. Old Fast flare
already uses an area raster, so an artificial supersampling cost must not be
added to it. Its aggregate image result does not establish the stricter
independent significant-path regular gate. The larger native production phase
is now implementing the accuracy safeguards on the resident footprint engine.

Two additional demonstrated defects were repaired: the unknown-power upper
bound now includes source intensity and route geometry, and resident streaming
reverse transport now applies the explicit endpoint-source contract. The latter
previously caused a1.66% weighted calibration mismatch. Claude reports180 affected
CPU/GPU checks passing on its repaired development build; coordinator final-state
acceptance remains separate. The published handshake is
`validation/render-qualification27/frame-contract-ready.txt`.

The development preview/export integration now consumes one complete frame,
validates enabled physics before cache reuse, preserves backend failure reasons,
rejects cancelled results, and retains qualification separately from completion.
New focused checks include linear EXR pixel readback and previous-file preservation
on cancel. A wider UI/service run had138 passes and five failures: four assertions
of the retired draft-grid contract and one placeholder character. After migrating
those assertions and fixing the character, the affected20-check rerun passes.
These are functional tests. The actual large/constrained packaged walkthrough,
new native performance gates, chart/depth migration and sealed tester package
are still required. No tester build is promoted by this checkpoint.

Evidence under `validation/render-qualification27/`: `analytic-beam-turn4/`,
`bokeh-radial-turn4/`, `endpoint-cpu-abi13/`, `endpoint-cuda-abi13/`,
`small-screen-abi13-turn4/`, `small-bokeh-fast-abi13-turn4/`,
`old-flare-screen160/`, and the individual turn4 domain/field/budget receipts.
Historical failures below describe their named checkpoints and are retained
for provenance; they are superseded only where the current evidence says so.

## Immutable comparison baseline

`validation/render-qualification27/baseline/baseline-manifest.json` pins 471 files
and59,259,069 bytes, including Python, assets, native sources, actual extension /
CUDA binaries and audit scripts. Its file-inventory digest is
`d2c8f59c162502e018c3475f32c48c7cadd9ffd7a5737ee2d7a35e82b2e2a0f9`.
Every copied file and the still-current source were checked against its hash
during capture. This preserves the existing production estimator routes for
old/new comparisons after the live checkout changes. It is one bounded baseline,
not another copied Python environment or application package.

## Independent residual diagnosis

The coordinator ran the frozen baseline on the actual RTX3090 / driver617.42.
The 160-pixel normal and clipped Gauss cases include all66 order-2 paths, three
spectral bands, uniform/refined surrogates,512/4096 samples and four replicates.
Raw transport is unchanged; a diagnostic partitions the original signed residual
deposits into disjoint causes. Recombining the class images reproduces each
residual replicate at FP64 roundoff. No unknown outcome was observed. Evidence:
`validation/render-qualification27/residual-diagnostic/summary.json`.

| Case, refined4096x4 | Pixel-straddle spread | Validity-mismatch spread | Same-pixel power spread |
| --- | ---: | ---: | ---: |
| Gauss | 1.586e-7 | 7.410e-8 | 6.115e-14 |
| Clipped Gauss | 3.247e-8 | 1.711e-8 | 1.261e-14 |

The entries are sums of per-pixel/channel sample variances across the four class
images. They are diagnostic scales with few replicates, not calibrated coverage
or additive percentages of total variance; classes can covary. Nonetheless,
pixel-straddle and validity classes exceed same-pixel power mismatch by orders
of magnitude. Refining the old surrogate reduces boundary mismatch but barely
changes straddles at its existing interpolation tolerance. This supports changing
how images integrate finite footprints rather than changing FP64 sum order.

## Pending acceptance

No new accuracy, performance or tester-package gate is marked passed yet.
Adaptive area beams, common box-area response, enabled-physics validation,
matched-quality comparison, default route integration and packaged walkthrough /
export verification remain active work. Any failed or unresolved reference gate
must stay explicit until repaired; a smooth image is not a qualification.

## Independent analytic references and preliminary counterexamples

The coordinator implemented pixel-area disk/rectangle integrals in closed form,
including a linear power field and quadratic-map preimages. Two hundred random
translated rectangles were checked against independent adaptive one-dimensional
quadrature; the maximum absolute difference is6.13e-14. An initial endpoint
cancellation error was observed, retained and repaired before these verified
comparisons. Reference and driver hashes are bound to the probe units.
See `analytic-reference-check.json` and `analytic-old-verified/`.

At64x64, the old grid33/refinement0 circle-stop image loses17.523% of its power;
grid65/refinement2 still loses1.7435%. A small off-centre opening loses56.23%
and7.827%, respectively. These are algebraic ray maps with exact spatial
integrals, not validation of native optical transport.

The in-progress area-beam implementation reduces circle-stop regular error to
about0.0047% and Fast to0.0875%, with no signed impulses. Independent disk,
quarter-disk, hidden obstruction, varying-power and folded-map images are also
retained. The preliminary runs do not qualify the final renderer. In particular:

- The small opening has0.649% Fast and0.1365% regular power error, exceeding the
  declared0.5% /0.1% analytic budgets.
- An axis-aligned quarter-disk image is accurate but reports unresolved boundary
  leaves (114Fast /402regular), so its numerical completion is not accepted.
- The initial probe's static `regular_tight` overrides were no longer tighter
  than every changed default. Those rows are not convergence evidence. The
  probe now halves the actual preset position, power, boundary and crossing
  tolerances, increases depth and witnesses, and pins its helper hashes.

Evidence: `analytic-beam-preliminary/` and `analytic-beam-topology/`. Required
final-state reruns and repairs remain open.

For bokeh background, a separate flat-aperture case uses the exact irradiance
from an offset circular aperture at a parallel differential sensor patch,
integrated over each pixel. Its expression is checked against direct aperture
area quadrature at five offsets; two pixel quadrature orders agree within1e-12.
The case has an8mm aperture,5mm sensor separation and40mm square sensor at16x16.
It is a controlled integration test, not a glass-lens model.

The current Fast /regular candidate has65.65% /29.02% raw L1 error there, and
56.16% /6.97% power error. Replacing its node estimates with exact values while
retaining the same interpolation still gives66.26% /29.18% L1. This isolates the
coarse field interpolation as the dominant discrepancy; claiming a box response
does not by itself establish pixel-area accuracy. Evidence:
`background-analytic-preliminary/summary.json` and `interpolation-isolation.json`.

The same aperture case was also run through the actual native Air-plane geometry
without the controlled tracer. Fast /regular L1 errors are65.67% /29.04%, with
56.19% /6.95% power error. The unrestricting100mm front plane and8mm rear aperture
have no refractive-index change, so the independent view-factor reference still
applies. Source stayed unchanged through the probe. Evidence:
`background-native-preliminary/summary.json`.

## Stored-point budget counterexample

An independently observed owned32x21 two-light CPU diagnosis reached a
23,448,858,624-byte working set. The process completed before the coordinator's
cancellation attempt; a PID check prevented intervention after its exit. This
is one observed working set, not a measured peak. Its completed results include
unresolved budget/topology work and cannot serve as a converged reference.
See `cpu-resource-checkpoint.json`.

A small controlled circle-stop case independently reproduces the budget defect:
with `max_points=10000`, one path, three bands and32x32 output, the frame retains
27,558 points while reporting every unresolved counter, including budget, as zero.
The source stayed unchanged during the probe (`point-budget-initial.json`).
Bisection intermediates and integration probes append through a path without
the subdivision budget check. Both real allocation limits and truthful failure
accounting need repair before full-scene campaigns or package integration.

## Polarized endpoint-source investigation

The coordinator checked the source/detector frame issue on11 transmitted rays
through a tilted/decentred Gauss in ordinary and coated configurations, using
the Python Jones/coherency reference on frozen native geometric event paths.
For the existing world-X transverse basis, reversing direction flips the second
basis vector. With Z=diag(1,-1), the tested endpoint relation is
J_forward = Z J_reverse_transpose Z. Evaluating the original source coherency
with that matrix matches native forward power within5.24e-15 relative. Applying
the same source Stokes vector directly along the reverse path differs by up to
0.143% in this probe. Evidence: `polarization-endpoint-probe.json`.

This is a promising implementation route, not a completed source-basis repair
or an independent optical qualification. Camera measurements must use the
source at the object endpoint while ordinary optical propagation retains its
stated input/output frames. The official
[Mitsuba polarization documentation](https://github.com/mitsuba-renderer/mitsuba3/blob/master/docs/src/key_topics/polarization.rst)
also explains why forward radiance and backward importance require different
matrix ordering and consistent reference frames. Our transpose relation is an
inference checked against this project's basis convention and paths.

## Final handoff counterexamples and corrective work

The later handoff probes supersede the preliminary counterexamples above.
They used unchanged source throughout each run and genuinely tighter regular
settings. The quarter-disk boundary counters are resolved. The hidden opening
still has2.10455% Fast power error and0.17447% regular error, with1.93346% raw
Fast/regular image L1. Halving the actual regular tolerances reduces its power
error to0.04427%. See `analytic-beam-handoff/`.

Actual Air-plane background transport still has65.6689% /29.0374% Fast/regular
image L1 error (`background-native-handoff/`). An independently integrated
overlapping-emitter case has13.1736% low Fast power and0.6334% high regular power
(`emitter-overlap-handoff/`). Its exact last-matching-disc visible-area fraction
is0.7918239226763445; the candidate's16/64 source points do not integrate that
visible domain accurately. The stored-point cap also still fails:14,985 retained
points with `max_points=10000` and no reported budget failure
(`point-budget-handoff.json`). These issues were bundled into the first corrective
turn of the explicitly reactivated manager. The renderer remains unpromoted.

The coordinator has now run a separate streaming power reference through the
immutable old optical transport. It integrates independent full-disk Sobol
points and retains per-path/replicate power and pixel-centroid moments for640
and1280. Strict sensor edges, physical loss and unknown outcomes have separate
accounting; a controlled self-check passed. It is an independent integration
audit, not independent validation of the optical model.

The complete clipped66-path run uses262,144 points per band in8 independent
scrambles (`power-reference-clipped-18/`). Its faint path(7,5) received a further
4,194,304-point audit per band and scramble (`power-reference-clipped-22-p20/`).
Observed relative standard errors there are0.0111%,0.0125%,0.0259% acrossRGB,
compared with0.0868%,0.1319%,0.1749% in the smaller audit. Scramble spread is a
precision diagnostic, not calibrated coverage or proof of unseen support.
Uncertainty must resolve the fixed gate; it does not increase the allowed error.
Each output includes exact driver and frozen runtime identities. Normal and
decentred references, final candidate comparisons, performance and package gates
are still in progress.

## Independent post-turn3 checkpoint

The90-minute managed turn timed out after preserving its changes. Its final
targeted test continued and completed153passed/13skipped; the coordinator
confirmed that those owned consumers then exited. This is test evidence, not
a successful managed final result or release qualification. CPU now hasABI12;
CUDA remains the pinned oldABI11 until the coordinated rebuild.

The coordinator reran the seven independent analytic cases, actual native
overlapping-emitter flux and finite-emitter radial/box response on unchanged
checkpoint source. All analytic energy and99th-percentile pixel gates now pass,
as does regular half-tolerance convergence. The hidden opening improves to
0.22591% Fast power error and0.021632% regular error. The point-budget regression
now retains4,569 points within its10,000-point cap. Native overlapping-emitter
power errors are0.009492% Fast and0.003435% regular. These repaired findings
should not be treated as still open.

Remaining demonstrated checkpoint issues are:

- Quarter-disk completion has regressed: despite3.08e-5 raw image L1, Fast
  reports13,836 unresolved topology operations; regular reports75,660 topology
  and51,462 budget operations. An accurate image does not clear those flags.
- The independent finite-emitter Air case passes power and radius checks in
  both modes. Regular image L1 is0.07878% with all local pixels passing. Fast
  image L1 is0.24046%, but only89.53% of lit pixels pass the predeclared local
  error rule. Against regular, Fast L1 is0.16815% and local agreement92.43%,
  below the required99.5%. The small hidden obstruction also narrowly misses
  that local gate at99.49875%. Low total L1 cannot replace local agreement.
- The proposed rear-plane domain refuses a known-valid ray through a tilted
  finite Air aperture. Its sampled sag enclosure also underestimates a supported
  even-asphere maximum. The latter illustrative ray is nativeUNKNOWN, not a
  measured lost-power contribution; it establishes missing domain coverage.
- Finest-level field keys merge distinct midpoint coordinates. An exact
  biquadratic field1+x^2 integrates to1.4583333 rather than4/3 with unresolved0
  in the small internal property check. Exact interpolant integration still
  requires evaluating the intended nodes.
- The native camera adjoint currently applies to all reverse traces. On49
  valid skew/coated paths, a general reverse launch-source coherency differs
  from the returned Jones matrix's direct contraction by up to1.20869% in
  power. Camera/object-endpoint and general launch-source propagation need an
  explicit contract choice; preserving the raw Jones matrix alone does not
  preserve both power/Stokes contracts.

Evidence: `analytic-beam-turn3/`, `point-budget-turn3.json`,
`emitter-overlap-turn3/`, `bokeh-radial-turn3/`, `rear-tilt-turn3.json`,
`rear-bound-turn3.json`, `field-grid-turn3.json`, `reverse-contract-turn3.json`.
All probes recorded unchanged source. The second corrective turn is active;
no new renderer default, performance acceptance or tester package is promoted.

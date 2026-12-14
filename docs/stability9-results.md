# Lens Studio 0.9.0 qualification

This is a tester candidate. Implementation, measured numerical accuracy, local
desktop operation and performance targets are separate evidence. The affected
tester PC has not been reproduced here. The supplied historical `application.log`
contains repeated preview calculation failures but no fatal startup trace, and
its source line references do not match the current build. A local startup
recovery test does not establish the cause of that specific crash.

## Changes and defaults

Graphics/compute probes use owned helper processes, bounded timeouts and native
fault logs. The Opening window remains until a stable desktop. A failed desktop
worker receives one CPU recovery; fallback is remembered by build identity.
Retry GPU clears it for the next launch. Diagnostic exports include the executable
identity, startup stages, adapter/driver information where available and fallbacks.
Failed unchanged previews retain the last valid image without resubmission loops;
relevant edits or an explicit restart retry. Scientific failures keep evidence.
Invalid saved font-scale/contrast values fall back safely, so corrupt readability
preferences cannot defeat both graphics and CPU startup attempts. Inspection
toolbars scroll when narrow and resize after font changes, retaining saved splitter
proportions without hiding controls.

Numeric fields show compact values while preserving typed/stored precision. Drag
increments are quantized relative to the starting value; Shift continuously
reduces motion to 0.1×, Escape restores the start and release creates one Undo step.
Fake Glass uses actual sag/transforms with sorted blending and selected outlines.
It is illustrative display only, 25% default opacity, adjustable 10–70%; Solid
remains default. Cleanup is off; raw linear data is never peak-clamped.

Jitter now exposes shared immutable contracts, independent variables and all
measured goal families, explicit focus/structural policies, conditions, constraints,
presets, cancellation, checkpoints, Pareto comparison and one-step verified Apply.
Balanced is 256 evaluations or 60 s, seed 42, fixed sensor and structure locked.
Candidate and incumbent require matched independent CPU validation and pupil
convergence. [Optimizer Help](jitter-optimizer.md) documents units and required data.

## Renderer measurements

The host is an RTX 3090 (24 GB), NVIDIA driver 616.64, Windows WDDM, CUDA 12.8,
Python 3.13 and pinned Qt 6.11.2. Unrelated desktop GPU load can vary. Release
native builds use ABI 9 and SM 7.5/8.0/8.6/8.9/9.0 plus forward PTX; runtime proof
on other GPUs is outstanding.

Optical/path/proposal buffers are cached by complete relevant settings. Reference
GPU batches accumulate resident images and compact ray statuses with one image
readback. Flare resident accumulation avoids per-path full-frame reads. Weighted
pupil calibration and supported physical image transport use CUDA. Path batches
are limited by a 128 MiB work estimate rather than a fixed two-path physical limit.
All enabled reflection/refraction paths and raw transport weights remain intact.
Preparation, trace/accumulation/diagnostics, readback, memory and CPU presentation
are reported; whole-window presentation timing is measured separately.

Scene-conditioned proposals use a separate measured pilot and adapt between
batches. Complete mixture PDFs retain a 5% uniform component; wavelength
accumulation is balanced. The approach follows
[multiple importance sampling](https://pbr-book.org/4ed/Monte_Carlo_Integration/Improving_Efficiency).
The adaptive prototype is qualified only by the documented cases, not every
possible scene or prescription.

Initial matched-time Reference qualification used four independent R2 scrambles,
256×160 images, polarization enabled, identical 1.5 s per-seed budgets, and an
independent 1,024-phase dense comparison. The initial prototype measured
3.4–17.1× sample-throughput improvement and 78–97% lower between-seed variance.
The larger case extends the four-surface Zoom with four transparent planar
interfaces, preserving focus/radiance; it is not a larger Double Gauss.
Final release-build measurements are recorded below and in the included JSON.

| Physical Reference case | Sample throughput | Between-seed variance reduction | Dense-comparison MSE reduction |
| --- | ---: | ---: | ---: |
| Double Gauss, 12 surfaces | 10.67× | 97.0% | 96.7% |
| Rotated anamorphic, 4 surfaces | 17.30× | 97.0% | 96.2% |
| Extended Zoom, 8 surfaces | 11.86× | 81.6% | 78.7% |

These compare the previous CPU physical transport with resident/adaptive CUDA at
matched time. Preparation is reported separately and the last native batch may
slightly exceed the nominal budget. They are sample-throughput measurements,
not whole-desktop frame rates or a claim about every lens.

Alternating flare policies at 1280×720 with a 33-point pupil grid measured 1.56×
for ordinary Zoom and 1.08× for ordinary Double Gauss. Physical-model cases
measured 4.66× for Double Gauss, 10.95× for clipped Double Gauss and 2.73× for
rotated anamorphic. Weighted calibration speedups were 4.36×, 2.15× and 2.10×
for Zoom, Double Gauss and anamorphic. This uses the former two-path/readback
policy on the same transport, not a timing comparison with the original simulator.

Dense flare qualification reuses independently accumulated four-million-ray Sobol
references per path/band for Zoom, Double Gauss and a clipped Double Gauss source.
Refined 65-grid footprints must meet <2% per-channel integrated energy error and
<5% normalized L1. These refined accuracy settings are separate from interaction
and whole-desktop performance settings. The 33 ms target is not claimed from
solver-only timing, or from an externally contended desktop measurement.

Final refined dense results: maximum per-channel energy errors 0.231%, 0.427%
and 1.232%; normalized L1 errors 1.776%, 0.665% and 2.803% for Zoom, Double Gauss
and clipped Double Gauss respectively. All three tested accuracy cases pass.

Final packaged Vulkan, 31 complete submitted frames per case at 1280×720:

| Case | CUDA warm p95 | OptiX warm p95 | CUDA cold frame | OptiX cold frame |
| --- | ---: | ---: | ---: | ---: |
| Zoom, six complete paths | 79.4 ms | 82.2 ms | 109.2 ms | 2462.8 ms |
| Double Gauss, 66 complete paths | 139.9 ms | 145.2 ms | 179.6 ms | 136.0 ms |

The 33 ms target remains unmet in these measurements. No other owned benchmark
ran concurrently, but ambient GPU utilization was 38% before the run; an
uncontended-hardware result is not inferred. OptiX's warm timing is close to CUDA
on these cases, while its first initialization is expensive. Default-backend
admission on broader physical models/designs remains open; CUDA stays default.

At matched 0.5 s accumulation budgets after warmup, four scrambled point-bin seeds
were compared with deterministic grid-65/refinement-2 footprints on those three
cases. Footprint MSE against the independent dense images fell by 99.95–99.99%;
flux in the reference's brightest region was retained at 98.6%, 99.7% and 96.7%.
Raw peaks were not clamped and cleanup was off. Deterministic seed variance is
zero by construction; dense energy/L1/MSE quantify remaining discretization bias.
The final native batch can exceed the nominal budget; actual elapsed values are
reported. Physical-model variants and other reflection orders need their own
dense references.

The original shared simulator has no controllable matched baseline in this
workspace. Its executable, private implementation and datasets are not included.
No superiority claim against that simulator is made. OptiX remains opt-in until
accuracy and whole-frame speed admission pass; CUDA/CPU recovery remains available.

## Jitter and model qualification

The bundled pilot uses 5,000 physically evaluated generated records, 4,741 feasible,
48 complete prescription families. Training uses 3,750 records/36 families;
12 held-out families/1,250 records span one to four elements. Perturbations stay
in the same family. A 2% complete-geometry/index cross-split audit found no near
duplicates; expert-reviewed published-family training remains future work.

Thirty-six paired held-out searches measured 2.04× median provisional time to the
same search merit, 0% median independently verified merit improvement and 100%
verified feasibility for both methods. The 15% quality target failed, and time
to the same independently verified threshold was not established by search
history. Guidance is therefore experimental, off by default. Supported, familiar
heads only rank candidates; every accepted improvement uses the physical solver.
[Weights, corpus, generator and coverage provenance](jitter-model-provenance.md)
are bundled. NumPy inference is offline; training tools stay in the source checkout.
Expansion tooling supports 100,000 records, but that expansion and additional
wave/bokeh/flare model heads have not been trained or qualified for this package.

The legacy comparison reports common independent CPU objectives alongside each
search's original score. Legacy refocuses the sensor per proposal and uses a
linear score; new Jitter defaults to fixed sensor, squared tolerance-normalized
merit and reserved independent validation. These are explicit policy differences,
not an interchangeable speed comparison. A broader rotated-anamorphic XY/spectral
case compares conventional search with local learned trust regions. Results must
be read by case; no general optimizer speed/quality improvement is asserted.

With seed 42 and 64 evaluation slots, the shared 31-grid CPU objective measured
legacy/new merits of 136.38/12.34 (singlet), 28.36/3.13 (Zoom), and 5.08/1.17
(Double Gauss), subject to the focus-policy differences above. The broader
rotated-anamorphic case improved verified merit from 1955.40 to 1040.38 using
conventional search and 1053.88 using local models; local guidance did not improve
that case. All reported new candidates passed independent validation.

## Runtime and release evidence

All 448 regression tests pass against the final ABI 9 release binaries. Frozen
verification matches 134 runtime modules, native binaries, shaders and bundled
assets to the current source. The tester executable SHA-256 is
`f1c1b40edf554893c7d399a5e5a671904650a3a54ddf919789df1c81d1cc6d09`.

Owned final packaged desktop probes pass on Vulkan, D3D11 and CPU, covering Fake Glass, selection,
exact entry/scrubbing, Shift, Undo/Escape, Help, verified/cancelled Jitter,
last-image failure behavior, raw exports, Blender pause/resume and resource drain.
Startup probes pass helper faults/timeouts, one CPU recovery, remembered
fallback, corrupt fallback and rapid relaunch. Two normal packaged launches reach
a stable window and close both worker and supervisor cleanly. CPU and GPU packaged
self-tests pass project/bundle and scientific export consumer readbacks.
Final packaged checks, source/native
hashes, tests and measured timings are attached to the package release manifest.

External gates remain: affected tester EXE/hardware retest, clean-machine launch,
CPU-only hardware, lower-memory GPUs, other drivers and production Blender scenes.
Failed/pending gates keep `release_ready` false. Preserve this package's exact EXE
and Export diagnostics when reporting issues; nothing is uploaded automatically.

# Lens Studio 0.11.0 performance candidate

The ABI 11 pass delivers shared bokeh transport, GPU calibration/presentation,
complete-path flare reuse, faster GPU navigation and bounded multiple-fidelity
Jitter. Cached bokeh-plane updates and tested GPU navigation meet their targets.
The 33 ms whole-desktop flare target and pretrained search admission still fail;
this is a tester candidate with `release_ready=false`.

Qt 6.11.2, schema 4, FP64 optical transport, raw linear exports, editing/Undo and
Blender pause/resume are preserved. CPU, CUDA and OptiX were rebuilt together.
The previous 0.10 tester and its evidence remain available.

## Final packaged desktop measurements

Windows 11, RTX 3090, driver 616.64, DPR 1, CUDA compute and Vulkan presentation.
Each lens has five runs and 300 warm frames at 1280 x 720, with every enabled
order-2 path and a 33 x 33 interaction pupil grid. The timer includes the source
edit, queued preparation, tracing, accumulation, diagnostics, readback, inspectors
and submitted RHI frame. It does not measure the monitor's scanout.

| Lens | Complete paths | Warm median, ms | Pooled warm p95, ms | First-frame range, ms |
| --- | ---: | ---: | ---: | ---: |
| Zoom study | 6 | 46.32 | 51.19 | 44.94–90.80 |
| Double Gauss study | 66 | 91.18 | 97.09 | 77.28–117.89 |
| Samsung 18–200 ED OIS | 465 | 162.73 | 173.17 | 145.16–160.82 |
| Sigma 70–210 APO Zoom | 465 | 161.09 | 198.01 | 123.29–173.46 |
| Superwide 1.332x anamorphic | 253 | 104.33 | 183.75 | 116.58–177.72 |
| Sigma 24 mm Aspherical Macro | 210 | 144.12 | 164.30 | 132.47–159.59 |

P95 uses an interpolated percentile over all 300 warm frames, with no outliers
removed. First frames follow document resets; later resets can reuse process
dependencies and native caches, so they are not separate cold process launches.
Document replacement took 11–49 ms; import timing is recorded separately.

Continuous telemetry contains 2,098 samples over 229.9 seconds, with a maximum
115 ms sample interval. The shared desktop had external GPU activity; total GPU
memory reached 18,858 MiB and utilization reached 100%. The final run has visible
outliers. These observations do not qualify the uncontended RTX 3090 target, and
there is no controlled 2x comparison against the preceding GPU build.

Mean warm solver stages identify different bottlenecks: Double Gauss rasterization
takes 27.51 ms; Samsung/Macro transport takes 51.63/58.14 ms; Sigma Zoom transport
and rasterization take 25.56/41.84 ms. Final image readback takes about 2.3–2.6 ms,
with additional texture preparation/submission and UI scheduling. Last-paint RHI
measurements are CPU timings and can describe a cached repaint, not device
completion. The 3 ms display target is not admitted from those measurements.

The complex prescriptions remain sampled previews. In particular, the Sigma
Zoom screenshot reports numerical transport failures and an incomplete preview;
successful import or rendering does not qualify that prescription scientifically.

## Bokeh, Fast and navigation

Bokeh uses a 49 x 49 pupil grid and a 160 x 160 image; cached-plane p95 covers 30
sensor-plane changes from the same immutable exit rays. Cold includes transport,
topology and first reconstruction. The first Samsung request also includes the
first dependency import. CPU/GPU reconstruction L1 is below 0.00003% in these cases;
that parity does not establish pupil-sampling convergence.

| Lens | Bokeh cold, ms | Cached plane p95, ms | Fast interaction scene p95, ms | Fast idle scene p95, ms |
| --- | ---: | ---: | ---: | ---: |
| Samsung 18–200 | 462.12 | 1.18 | 21.45 | 28.42 |
| Sigma 70–210 | 27.78 | 0.94 | 23.44 | 34.48 |
| Superwide anamorphic | 21.33 | 0.76 | 24.74 | 32.35 |
| Sigma Macro | 42.39 | 0.99 | 23.05 | 30.48 |

Cached bokeh passes 8 ms; first-use and Macro cold requests miss 33 ms. Fast scene
timings cover 30 scene changes at 640 x 400 after calibration. Fresh-calibration
p95 spans 72–133 ms in interaction mode and 97–157 ms at idle. Interaction uses 48
pupil samples and idle refines to 72 where the pupil warrants it. Sampling differs
from the preceding package, so these are not matched-quality speed ratios.

| Double Gauss view | Vulkan navigation p95, ms | D3D11 navigation p95, ms |
| --- | ---: | ---: |
| Solid | 13.60 | 5.93 |
| Fake Glass | 7.41 | 4.69 |
| Wire | 7.14 | 3.41 |

All tested GPU views, including the counterrotating anamorphic study, pass 16.7 ms
at the reported 462 x 569 DIP viewport. CPU navigation is functionally verified;
its Double Gauss Solid view takes 48.74 ms and does not meet the GPU timing target.
Upright orbit, distinct standard views, mixed-Shift pan without jumps, Escape,
stable pivots and display-only changes pass in the actual packaged windows.

## Runtime and ML admission

The final runtime passes 513 source tests, packaged CPU/Vulkan/D3D11 desktop
checks, CPU/GPU self-tests and two normal packaged startup launches. Coverage
includes numeric precision, Undo/Escape, glass selection, Jitter Apply/Undo and
cancellation, Help, raw exports, project interchange, retained valid previews and
Blender pause/resume. Frozen verification matches 143 runtime modules and all 67
native, PTX, shader and model assets; training frameworks are excluded.

Executable SHA256:
`626bca4ef8a5c37eaf6805205126c09b0e49fac32195596c1d02ab903218c657`.
The adjacent ZIP verification records archive identity and every member hash.

Final ML admission covers nine held-out families, three seeds and four methods:
108 runs in total. Each family class contains nine conventional/hybrid comparisons.
The 64-evaluation or 15-second budget includes initialization, proposal ranking,
physical search, promotions and CPU final validation.

| Family class | Median verified speed ratio | Median verified merit improvement | Feasible conventional / hybrid | Admitted |
| --- | ---: | ---: | ---: | --- |
| Ordinary | 0.00x | -4.06% | 9 / 9 | No |
| Aspheric | 0.96x | +3.04% | 9 / 9 | No |
| Anamorphic | 0.87x | +1.45% | 9 / 9 | No |

A speed ratio of zero includes trials that did not reach the comparison merit.
No class meets 2x verified speed and 15% better merit. Boosted trees outperform
the neural ensemble on held prediction checks (mean standardized metric MSE
0.426 versus 0.528), but better prediction is not a verified search improvement.
The generated feasibility pilot is not an expert-reviewed optical corpus.

## Implemented

Linear RGB presentation, exposure, scaling, desqueeze and comparison use floating
GPU textures. CPU presentation remains available. The two inspectors share one
immutable packed payload; navigation/exposure do not reupload unchanged frames.
The ghost table formats visible rows lazily and overlays use cached batched paths.
GPU Wire caches world geometry and changes camera uniforms during navigation.

Forward point-source bundles coalesce identical transport requests. Each subscriber
can cancel independently; an obsolete batch cannot be revived. Cached bokeh
reconstructs multiple planes on GPU, with cached topology/colors and correct
outgoing-medium absorption, optical path length and downstream barrel clipping.
Image-side samples have different PDFs and never alias a point-source bundle.

Pupil pilots, edge refinement and quadrature run on GPU, including supported
physical models. Incremental image transport avoids the scientific event tape;
the full event/Jones reference remains available. Fast uses 48 pupil samples while
interacting and can refine to 72 at rest, plus a denser field grid for curved mapping.
Eight neighboring CUDA lanes reduce each pixel's FP64 pupil integral without
dropping samples. Fast remains a geometric estimate with explicit sampling limits.

Complete flare paths share a prefix DAG and cached CUDA Graph where measurements
support it. Polynomial aspheres retain independent streaming transport because
the DAG prototype regressed. Physical weighting preserves coating order,
polarization, absorption and Fresnel transport. Buffers remain resident across
path batches; diagnostics are compact. A priority queue hands off at synchronized
native boundaries with separate owner buffers and cancellation between batches.

Jitter batches/caches descriptors and shares a private catalog across candidates.
Index/dispersion changes copy only the affected glass, including linked inputs.
Guidance initialization/ranking share a 10% time credit. Search/promotion/default
CPU validation use 11/21/31/47 pupil grids, preserving every condition and metric
floor. Every tier counts. Local measured per-objective errors and evaluation cost
rank proposals; independent CPU transport decides acceptance.

The 5,000-record paired pilot compares neural and boosted-tree ensembles on complete
family splits. Trees win prediction checks. Separate error heads are qualified
only for transmission, clipping and spot-circle radius. No search family is
admitted; pretrained guidance remains experimental and off by default. The older
100,000-record model and its failed admission evidence remain available.

## Qualification scope

Testing uses Windows, RTX 3090 driver 616.64, and DPR 1. The actual desktop has
background GPU activity even after owned probes close; reported desktop timings
are shared-host observations, not uncontended 33 ms qualification. Final packaged
measurement uses five runs, 300 warm frames per lens at 1280×720, complete order 2,
and continuous GPU telemetry. Cold frames, document loads and sampling are separate.

Three refined grid-65/refinement-2 flare cases at 320×180 pass retained independent
four-million-point dense references: maximum channel energy error 1.24%, image
L1≤2.81%, including the clipped Double Gauss source. CPU scientific-event tests
independently check incremental transport and orders 2/4/6/8. These spatial cases
do not qualify arbitrary caustics, all enabled physical models or interaction grids.

Fast's independent 768-sample image comparison at 160×100 reports L1 errors around
17.1% Samsung, 4.8% Sigma, 7.3% anamorphic and 7.1% Macro. The denser idle pupil
slightly improves Sigma/anamorphic error. Samsung/Macro show little benefit in
these conditions; Fast is not promoted to a dense-reference accuracy claim.

Five-seed Reference policy comparisons preserve raw peaks and complete PDFs.
They compare CPU physical transport with resident/adaptive CUDA at matched wall
time; they do not qualify an improvement against the predecessor GPU build. Deterministic
flare footprints have zero between-seed variance by construction; dense L1/energy
and bright-region flux separately report their discretization bias.

## Rejected prototypes and remaining limits

Compact CSR/occupied-tile rasterization was slower on the measured prescriptions.
It remains an explicit prototype with complete-energy overflow fallback; fixed
tiles are default. Adaptive flare subdivision still uses host control and batched
GPU tracing/accumulation. Moving the entire refinement controller to GPU remains
work; the current prototype is not claimed fully resident.

The 33 ms whole-desktop flare target, complex matched-quality 2× and 50% noise
reduction versus the preceding GPU package remain unqualified. Cached bokeh-plane
updates pass 8 ms, but first-use dependency loading and Macro cold calculation can
miss 33 ms. GPU transfer/composition still needs measured improvement before the
3 ms display target is claimed. Cross-candidate physical GPU batching remains work,
along with fully resident refinement and fewer transfers on the display critical path.

Nsight Compute 2025.1 launches with local sections, but hardware counters fail with
ERR_NVGPUCTRPERM for this Windows account. Stage/whole-window timing is retained;
profiled timings are excluded. The supplied original simulator's CLI reports
"no kernel image is available" on the 3090 and cannot reproduce the complete
path/settings contract here. No original-simulator speed ratio is admitted.

The affected tester startup crash is still unconfirmed: its log has preview
failures but no matching fatal startup trace. Current recovery tests contain
probe faults/timeouts and test CPU fallback; they do not prove that machine fixed.
Clean-machine installation, other drivers/GPUs, physical user acceptance and
production Blender scenes remain external gates. Private installed prescriptions
and training dependencies are excluded from the tester package.

Detailed timing, qualification, screenshots, model provenance and the release
ledger accompany the candidate under `verification`. Follow the
[tester checklist](TESTER-QUICKSTART.md) and [optimizer help](jitter-optimizer.md).

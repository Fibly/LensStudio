# Performance and ML Jitter implementation results

This is the historical 0.13 performance campaign. The October 21 scheduler,
resident refinement and staged model follow-up is recorded in
[targets21-results.md](targets21-results.md). Its source and evidence identities
are separate from the package and timings in this report.

The scheduling, evaluation, instrumentation and staged ML campaign are implemented
and functionally verified. The 5,000-record pilot did not qualify for expansion
or model admission. Desktop flare, fast-sampling accuracy and complex-rendering
targets remain unmet. This is a **development candidate, not a qualified release**.

The implementation retains Python/PySide6, 0.13.0, schema 4, native ABI 11,
shape-preserving previews, FP64 transport and raw-linear exports. The dirty
checkout, earlier review fixes, private presets and previous packages are preserved.

## Implemented behavior

- Draft dispatch follows completion and retains one running draft plus the newest
  pending candidate, capped at 30 Hz. Cancellation, generation checks and one Undo
  per gesture remain enforced.
- Workers prepare immutable raw-linear display payloads outside the GUI thread.
  Existing textures and staging resources are reused; Qt retains uploaded storage
  and retires graphics resources. Exposure-only edits queue no optical work.
- Operation-owned evaluation contexts reuse compatible prepared optics, pupil
  launches, spectral packing and traces across objectives. Sensor-only edits use
  separate image planes. Pickups and rules prevent unsafe geometry reuse. Candidate
  material state is isolated, and selected conditions and constraints still apply.
- Ordered, bounded `evaluate_many` retains per-item failures, cancellation and
  actual measurement accounting. Independent Apply verification always performs
  fresh CPU measurements and convergence checks. Jitter feedback stays sequential.
  Scalar objectives without reusable extra measurements bypass context overhead.
- Condition batches and optimizer finite-difference batches are experimental and
  remain disabled by default: matched outputs passed, but timing gains were not
  consistent. Fixed tiles, full reflection paths, overflow fallbacks and independent
  asphere transport remain available. Native sources and binaries are unchanged.
- Benchmark records include source, binary/model hashes, hardware, driver, settings
  and continuous GPU telemetry. Jobs expose queue admission, work and delivery
  stages; rendering records preparation, trace, raster, readback and upload stages.
  Evaluation-limited search and real Quick/Balanced time budgets have separate modes.
- Generation is resumable, uses four CPU workers with one numerical-library thread
  each, freezes engine/generator/corpus/split identities, and keeps per-objective
  convergence masks. Infeasibility and numerical failures are separate outcomes.
- The versioned campaign compares trees and residual MLPs on calibration ranking
  and verified search, freezes the non-ML reference, and evaluates four search
  methods on held-out families. It preserves uncertainty, abstention, at least 20%
  conventional exploration and the 10% overhead allowance including initialization.
  Installed model metadata is never overwritten by training or qualification.

## Measurement integrity

The optional `LENSSTUDIO_PRESENTATION_FENCE=1` diagnostic waits for GPU command
completion after composition/submission. Every accepted flare record must match
the uploaded immutable image and its completed render serial. Geometry navigation
uses the same completion mechanism. Normal presentation remains asynchronous.
Fenced runs include synchronization overhead and are not an estimate of normal
asynchronous display throughput. This measures GPU-completed composition, not
DWM/monitor scanout. Qt documents the
submission signal separately from completion; the additional finish operation is
essential here. [Qt QRhiWidget documentation](https://doc.qt.io/qtforpython-6.10/PySide6/QtWidgets/QRhiWidget.html#PySide6.QtWidgets.QRhiWidget.frameSubmitted)

A diagnostic audit found that 25 of 63 initial generation callbacks still referred
to the preceding uploaded image. The harness now rejects those callbacks. The
final C package was rebuilt and the entire five-run matrix repeated with strict
image matching. Earlier A/B timing reports are retained as superseded evidence.
Interaction intervals likewise count newly uploaded optical payloads rather than
repeated overlay paints or `show_array` calls.

Owned GUI processes are waited on explicitly. Plain PowerShell GUI invocation can
return before the application exits, so it is not accepted as completion evidence.
Normal-startup validation isolates settings, verifies the worker PID/executable
hash and closes the owned first-run guide and desktop normally. The final cold and
warm launches both completed with worker and supervisor exit code zero.

The workstation is an AMD Ryzen 9 9950X3D, 16 cores/32 logical processors, about
61.7 GiB RAM and an RTX 3090 24 GB, driver 616.64. Early probes experienced 98-99%
external GPU utilization. Later preflight measurements still showed about 21-22%
background utilization. Per-run telemetry is retained. Measurements ran
sequentially, but **controlled idle qualification was not achieved**; heavy-load
and lighter-background results must not be combined into a speedup claim.

## Desktop performance and accuracy

The final package ran five times on each graphics backend. Each run includes one
cold frame and 300 warm complete order-2 1280x720 frames per lens: 1,500 warm frames
per lens/backend. Every final recorded upload identity and completion check passed.
Pupil grid 33, refinement 0, all six Zoom and 66 Double Gauss ghost paths were used.

| Backend / lens | Five-run warm p95 range | Median run p95 | GUI display work p95 | 33 ms gate |
|---|---:|---:|---:|---|
| D3D11 / Zoom | 41.15-47.25 ms | 41.70 ms | 1.26 ms | Failed |
| D3D11 / Double Gauss | 51.06-59.78 ms | 52.64 ms | 1.04 ms | Failed |
| Vulkan / Zoom | 65.67-71.94 ms | 69.26 ms | 0.97 ms | Failed |
| Vulkan / Double Gauss | 78.55-84.06 ms | 79.67 ms | 1.04 ms | Failed |

Worker upload packing p95 was 2.44-3.20 ms and is outside the GUI display-work
column. All four display-work cases meet 3 ms. All 12 navigation cases (two lenses,
three shading modes, two graphics backends) meet 16.7 ms; the slowest is D3D11 solid
Double Gauss at 16.19 ms. No optical job or Undo mutation accompanies navigation.
Cold flare behavior is recorded independently in the raw desktop reports.

One paired desktop interaction run with identical diagnostic instrumentation gives
the following observations. This is not a repeated startup speed qualification.

| Observation | Baseline | Final |
|---|---:|---:|
| Process to first GPU-completed image | 4,546.5 ms | 3,719.5 ms |
| First drag draft, request to image | 132.0 ms | 100.5 ms |
| Body-drag GPU-completed interval p95 | 125.8 ms | 145.5 ms |
| Scrub GPU-completed interval p95 | 82.3 ms | 81.1 ms |
| Flare-drag GPU-completed interval p95 | 34.1 ms | 38.3 ms |
| Release to refined image callback | 154.2 ms | 151.5 ms |
| Bokeh request to GPU-completed image | 69.1 ms | 69.3 ms |
| Exposure GUI work p95 | 2.91 ms | 2.39 ms |

Exposure changes queued zero optical jobs in both runs. Release-to-image values
are callback latency, not a separate GPU-completed refinement latency claim.
The 30 Hz cap implies a minimum interval of 33.333 ms, so the literal <=33 ms draft
target is also incompatible with that cap. The requested threshold remains visible;
it was not rounded into a pass. The measured optical dragging intervals fail it.

Physical grid49 bokeh evaluation and cached-plane reprojection are measured
separately from whole-desktop request latency:

| Acceptance lens | Cold grid49 | Cached plane p95 | Result |
|---|---:|---:|---|
| Samsung 18-200 | 396.41 ms | 0.96 ms | Cold failed; cache passed |
| Sigma 70-210 | 19.58 ms | 1.01 ms | Both passed |
| Anamorphic 24 | 17.15 ms | 1.12 ms | Both passed |
| Sigma 24 asphere | 59.42 ms | 1.70 ms | Cold failed; cache passed |

The independent accuracy reference uses four million Sobol samples. Refined
320x180, grid65/refinement2 output passes all three tested cases: maximum RGB
energy error 0.23-1.23%, normalized L1 0.67-2.80%. The **timed** 1280x720,
grid33/refinement0 settings were compared using physical 4x4 pixel-area averaging,
without a fitted energy scale:

| Timed sampling case | Maximum RGB energy error | Normalized L1 | Accuracy gate |
|---|---:|---:|---|
| Zoom, slope 0.1 | 1.65% | 3.15% | Passed |
| Double Gauss, slope 0.1 | 3.51% | 3.64% | Energy failed |
| Double Gauss, slope 0.35 | 10.46% | 11.48% | Both failed |

Refined accuracy cannot be substituted for the timed fast-sampling gate. These
comparisons do not establish sub-reference-pixel caustic accuracy for every scene.

## Search and native probes

Three sequential evaluation-limited comparisons preserve an explicit 600-second
cap, separately from actual Quick (64 evaluations/15 seconds) and Balanced
(256/60) runs. Neither mode silently substitutes the other's time limit.

| Evaluation-limited benchmark | Baseline median | Final median | Output comparison |
|---|---:|---:|---|
| Quick Jitter, 64 evaluations | 0.663 s | 0.747 s | Same verified candidate and merit 199.036 |
| Balanced Jitter, 256 evaluations | 2.390 s | 2.523 s | Median merit 45.021 vs 46.047; lower is better |
| Classical optimizer, 60 evaluations | 0.619 s | 0.616 s | Identical result and cost 17,706.163 |

There is no measured Jitter speed gain here. Fresh independent verification adds
physical work; local ranking can vary under the wall-clock overhead allowance.
Classical throughput is effectively unchanged, rather than evidence of a 2x gain.

All 20 native alternative comparisons (default, independent transport, scatter,
compact tiles and host accumulation on four lenses) meet matched-output energy
<2% and L1 <5%. Heavy-load timing does not establish repeatable end-to-end gains,
so no alternative kernel was enabled. Fifteen condition-batching parity comparisons
passed, but Zoom/Double Gauss tail latency worsened, so batching stays opt-in.

A separate adaptive-refinement feasibility probe requested GPU residency but
reported `effective_residency=false` on all four lenses. The host-driven refinement
stage dominates cumulative profiled time for Double Gauss and the two complex
presets; those times include nested work and are not isolated GPU timings.
Current refined warm p95 observations range from 67.8 ms (Zoom) to 4,385 ms
(Samsung). A resident adaptive native interface is still required. **No new
resident refinement kernel, 2x complex throughput gain or independently bias-checked
50% variance reduction was delivered or qualified.** Conservative compact-tile
alternatives were evaluated; the existing faster fixed-tile path remains the default.

## ML pilot: expansion stopped

The staged corpus contains 5,000 records across 192 independently generated
families: 96 training, 48 calibration and 48 test. Coverage includes 3,750 explicit
stops, 1,145 plane-containing records, 1,145 cemented-group records, 4,685 zoom
records, 455 alignment variations and 131 search-trajectory records. Synthetic
glass combinations use physically parameterized dispersion; this is coverage of
the generator's domain, not qualification across all commercial glass catalogs.
Bundled studies and private presets were acceptance-only data.

There are 3,311 measured records, 1,487 infeasible records and 202 numerical
failures. Per-head valid counts differ: a failed objective does not invalidate
unrelated labels, and numerical failures are not negative feasibility labels.
Corpus SHA-256:
`fc408aa82c63c89727726882bc6305487ad570b00c6a738f4588dda0538961d2`.
The original generation engine is frozen with the corpus. Resume requires compatible
engine, generator and split identities; interrupted-tail recovery preserves the
original file, while corruption of complete records is rejected.

| Candidate | Calibration verified speed | Matched-time merit improvement | Expand to 25,000 |
|---|---:|---:|---|
| Residual MLP | 0.958x | 0.00% | No |
| Boosted trees | 0.954x | -2.43% | No |

The MLP wins verified search despite trees' lower aggregate prediction error.
Both exported candidates pass inference parity (128 vectors, three members,
rtol 1e-5). Error-interval coverage is head-specific, including RMS 86%, focal-x
83%, focal-y 92% and transmission 87.5%; this is not a blanket 90% guarantee.
The measured fidelity model qualifies only transmission and spot-circle heads.

Held-out search uses nine independent prescriptions (three per ordinary/aspheric/
anamorphic class), three seeds per prescription and four methods, totaling 108
trials. Entire prescription families are excluded from training and calibration.
The other held-out identities are not search-qualified. Each class has nine trials.
The shared budget is Quick, 64 evaluations/15 seconds, identical seeds, fields,
wavelength, conditions, constraints and starting information. Final merit and
time-to-merit use fresh CPU validation and a common 41-grid convergence check.
Unreached targets count as failures. References are selected on calibration data.

| Held-out class | Frozen reference | Hybrid verified speed | Merit improvement | Admitted |
|---|---|---:|---:|---|
| Ordinary | Conventional | 0.958x | 0.00% | No |
| Aspheric | Local only | 0.000x | -7.42% | No |
| Anamorphic | Conventional | 0.954x | 0.00% | No |

Feasibility remains 9/9 in each class. Ordinary and anamorphic guidance abstain;
only six aspheric trials observe pretrained rankings and five meet the overhead
allowance. No class meets both 2x verified speed and 15% merit improvement.
Calibration fails the 1.1x/5% expansion rule, so **25,000-record generation stopped
as required**. No new installed bundle or family admission was produced. An audit
confirms all eight installed model metadata/weight hashes are unchanged. Advanced
wave/image/flare and structural goals retain measured local search. Results are
bound to the campaign's frozen engine and do not support other budgets/goals.

Selected staged model: `campaign-v4/pilot-5000/models/candidates/residual_mlp`.
Weights SHA-256:
`0093990ebfbf8dcb68e6c6854f9b160f797ab5e7aecd5bc94123e983057c5de8`.
It is an experimental candidate, not an admitted installed model.

## Source and package verification

The final full suite passes **628 tests** in 312.59 seconds, with one known Euler
gimbal-lock warning. Ruff passes. Configured mypy checks pass for 18 source files;
this does not imply the entire repository is fully typed. CPU/CUDA/OptiX native
comparisons are exercised in the source suite. Focused regressions cover candidate
isolation, cache invalidation including linked sensor edits, trace-plane aliases,
batch parity/failures/cancellation/accounting, budget exhaustion, stale results,
checkpoint compatibility, payload ownership, completed-frame identity, family
separation, head masks, uncertainty, corruption, unsupported goals and abstention.

The final C package passes desktop workflow, concurrent drafts/Jitter, fresh
verification, actual queue exports/readback, CPU fallback, D3D11/Vulkan composition
and navigation, and an OptiX functional probe. CPU four-sample and CUDA four/nine-
sample 48x32 EXRs are reopened against independent raw-linear references: maximum
absolute error <=2.99e-8. Sample counts, exposure independence and the six-sample
immutable queued snapshot are preserved. Normal packaged cold/warm startup and
owned desktop close pass. This does not establish fault-injected recovery or
clean-machine startup on another workstation.

Candidate: `dist/performance14-20261010c/LensStudio/LensStudio.exe`.
Executable SHA-256:
`bdd734550e8859ef68a36adda0b228dc60d9f82cdf752b28e3bc5e6120c4de03`.
Frozen bytecode is compared to final source compilation for 152 runtime modules;
native binaries and installed assets also match. Final documentation and the
qualification ledger are included in this candidate directory. Older artifacts
and superseded measurements are retained separately.

The release ledger remains `release_ready=false`. Failed gates include fast
flare accuracy, 33 ms flare, ML admission and complex-rendering improvement.
Controlled idle, full endurance, an archive, clean-machine, CPU-only hardware,
lower-memory GPU, additional drivers and broader production Blender qualification
remain unproven. Functional CPU fallback on this RTX workstation is not CPU-only
hardware qualification. OptiX functionality is not default-backend admission.

## Evidence and reproduction

All evidence paths below are relative to that root and retained under
`.test-tmp/performance14`; they are development evidence, not a remote backup.

- `baseline/`, `baseline-fenced/`: original source/patch and identities; the latter
  adds diagnostic instrumentation only. Baseline source identity is
  `0adf06fa7a8ef355ee17a71f3dbe3b96feadbc4b79ab8a65dbb7db612641c0c2`.
- `delivery-baseline/`, `delivery-final/`, `paired-baseline/`,
  `paired-final-scalar/`: corrected completed-image observations and scalar search.
- `pilot-v4/`, `corpus-audit.json`, `campaign-v4/`: resumable corpus/frozen engine,
  split/coverage/installed-model audit, candidate calibration and held-out trials.
- `native-probe/`, `condition-batch.json`, `refinement-probe/`: matched-output
  alternatives, condition batching and adaptive-residency feasibility.
- `flare-accuracy/`, `flare-timed-sampling-accuracy/`, `bokeh/`: independent
  refined/fast accuracy and physical bokeh measurements.
- `qualified-d3d11/`, `qualified-vulkan/`, `qualified-navigation-d3d11/`,
  `qualified-navigation-vulkan/`, `qualified-cpu/`, `qualified-optix/`,
  `qualified-startup/`: final C package's raw records, telemetry, captures and EXRs.
  The directory prefix denotes artifact-bound checks, not passing speed targets.
- `qualified-source-suite.log`, `final-ruff.log`, `qualified-mypy.log`,
  `qualified-source-checks.json`: final source checks. The last diagnostic harness
  edit was exercised by the corrected paired interaction runs and rechecked by
  Ruff; the tested runtime modules remained unchanged.
- `results.json`, `packaged-source-final.json`, `final-identity.json`,
  `final-proofs.json`, `final-release.json`: aggregate results and final identities,
  package binding, explicit release proofs and pending/failed gates.

Use fresh output names and preserve prior runs:

```powershell
.venv/Scripts/python.exe scripts/benchmark_performance14.py --output <fresh> --source <baseline-fenced> --runs 3 --interaction --graphics d3d11
.venv/Scripts/python.exe scripts/benchmark_performance14.py --output <fresh> --runs 3 --interaction --graphics d3d11
.venv/Scripts/python.exe scripts/campaign_jitter14.py --help
.venv/Scripts/python.exe scripts/probe_native14.py --output <fresh> --frames 12 --complex
.venv/Scripts/python.exe scripts/run_performance11.py --output <fresh> --executable <candidate-exe> --runs 5 --frames 301 --core-only --graphics d3d11 --compute cuda
.venv/Scripts/python.exe scripts/run_performance11.py --output <fresh> --executable <candidate-exe> --runs 5 --frames 301 --core-only --graphics vulkan --compute cuda
.venv/Scripts/python.exe scripts/run_owned_validation14.py --output <fresh> --executable <candidate-exe> --mode cpu --graphics d3d11
.venv/Scripts/python.exe scripts/run_owned_validation14.py --output <fresh> --executable <candidate-exe> --mode navigation --graphics vulkan
.venv/Scripts/python.exe scripts/verify_packaged_source.py --executable <candidate-exe> --output <fresh-json>
```
